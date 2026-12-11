package com.cometbot.service;

import com.cometbot.model.Deadline;
import com.cometbot.repo.DeadlineRepository;
import net.dv8tion.jda.api.JDA;
import net.dv8tion.jda.api.entities.Guild;
import net.dv8tion.jda.api.entities.channel.concrete.TextChannel;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;

import java.time.Clock;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

@Service
public class ReminderService {

    private static final Logger log = LoggerFactory.getLogger(ReminderService.class);
    private static final DateTimeFormatter DATE_FMT = DateTimeFormatter.ofPattern("EEE, MMM d");
    /** Discord's hard limit is 2000; leave room for the header and truncation note. */
    private static final int MAX_BODY = 1900;
    /** Invisible indent: Discord trims normal leading spaces, Hangul fillers survive. */
    private static final String INDENT = "\u3164\u3164";

    private final DeadlineRepository deadlineRepository;
    private final SettingsService settingsService;
    private final ObjectProvider<JDA> jdaProvider;
    private final Clock clock;
    private final int beforeDays;

    public ReminderService(DeadlineRepository deadlineRepository,
                           SettingsService settingsService,
                           ObjectProvider<JDA> jdaProvider,
                           Clock clock,
                           @Value("${reminder.before-days:3}") int beforeDays) {
        this.deadlineRepository = deadlineRepository;
        this.settingsService = settingsService;
        this.jdaProvider = jdaProvider;
        this.clock = clock;
        this.beforeDays = beforeDays;
    }

    /**
     * Posts one reminder list per guild for everything that became due for a reminder:
     * deadlines due today, plus anything inside the {@code beforeDays} window. A window
     * (rather than an exact day) means an advance reminder still goes out if the bot was
     * down on the scheduled day or the deadline was added late.
     */
    @Scheduled(fixedDelayString = "${reminder.interval-ms:1800000}", initialDelay = 30000)
    public void checkDeadlines() {
        if (jdaProvider.getIfAvailable() == null) {
            return;
        }

        LocalDate today = LocalDate.now(clock);
        Set<String> guildIds = new LinkedHashSet<>();

        deadlineRepository.findByDueDateAndNotifiedTodayFalse(today)
                .forEach(d -> guildIds.add(d.getGuildId()));
        deadlineRepository.findByDueDateBetweenAndNotified3DayFalse(
                        today.plusDays(1), today.plusDays(beforeDays))
                .forEach(d -> guildIds.add(d.getGuildId()));

        guildIds.forEach(guildId -> sendDigest(guildId, false));
    }

    /**
     * Posts a single "Reminder" message listing the deadlines that currently apply to one
     * guild, instead of one message per deadline.
     * <p>
     * With {@code force}, deadlines are included even when their flags say the reminder
     * already went out, so this doubles as a "post it again now" tool.
     */
    public DigestResult sendDigest(String guildId, boolean force) {
        JDA jda = jdaProvider.getIfAvailable();
        if (jda == null) {
            return DigestResult.failed(0, "the bot is not connected to Discord");
        }

        LocalDate today = LocalDate.now(clock);
        List<Deadline> batch = new ArrayList<>();

        for (Deadline d : deadlineRepository
                .findByGuildIdAndDueDateGreaterThanEqualOrderByDueDateAsc(guildId, today)) {
            long days = ChronoUnit.DAYS.between(today, d.getDueDate());
            if (days > beforeDays) {
                break; // ordered by due date, so nothing later is in range
            }

            boolean dueToday = days == 0;
            if (!force) {
                if (dueToday && d.isNotifiedToday()) {
                    continue;
                }
                if (!dueToday && d.isNotified3Day()) {
                    continue;
                }
            }
            batch.add(d);
        }

        if (batch.isEmpty()) {
            return DigestResult.nothing();
        }

        String problem = sendText(jda, guildId, digest(batch, today));
        if (problem != null) {
            // Nothing is marked, so the next run tries again once it is fixable.
            return DigestResult.failed(batch.size(), problem);
        }

        for (Deadline d : batch) {
            if (ChronoUnit.DAYS.between(today, d.getDueDate()) == 0) {
                d.setNotifiedToday(true);
            }
            d.setNotified3Day(true);
            deadlineRepository.save(d);
        }
        return new DigestResult(batch.size(), batch.size(), false, null);
    }

    /** Outcome of one digest attempt, so callers can tell "nothing due" from "could not post". */
    public record DigestResult(int found, int posted, boolean failed, String reason) {

        static DigestResult nothing() {
            return new DigestResult(0, 0, false, null);
        }

        static DigestResult failed(int found, String reason) {
            return new DigestResult(found, 0, true, reason);
        }
    }

    /** @return {@code null} when the message was accepted, otherwise why it was not */
    private String sendText(JDA jda, String guildId, String text) {
        try {
            Guild guild = jda.getGuildById(guildId);
            if (guild == null) {
                return "the bot is not a member of this server";
            }

            String channelId = settingsService.getReminderChannelId(guildId);
            if (channelId == null && guild.getSystemChannel() != null) {
                channelId = guild.getSystemChannel().getId();
            }
            if (channelId == null) {
                return "no reminder channel is set — run /setchannel";
            }

            TextChannel channel = guild.getTextChannelById(channelId);
            if (channel == null) {
                return "the configured reminder channel no longer exists — run /setchannel";
            }
            if (!channel.canTalk()) {
                return "the bot cannot post in " + channel.getAsMention()
                        + " — give it Send Messages there";
            }

            // Wait for Discord to accept the message so a failure is retried next run.
            // Disallow every mention, so a deadline title can never ping anyone.
            channel.sendMessage(text)
                    .setAllowedMentions(java.util.Collections.emptyList())
                    .complete();
            return null;
        } catch (Exception e) {
            log.warn("Failed to send reminders in guild {}: {}", guildId, e.getMessage());
            return "Discord rejected the message: " + e.getMessage();
        }
    }

    /**
     * One header, then the date groups indented underneath, so several things due the
     * same day read as one group. Discord strips ordinary leading spaces, so the indent
     * uses Hangul fillers, which render as blank but survive the trim.
     */
    String digest(List<Deadline> batch, LocalDate today) {
        StringBuilder sb = new StringBuilder("**Reminder**\n");
        LocalDate currentDate = null;
        int included = 0;

        for (Deadline d : batch) {
            LocalDate dueDate = d.getDueDate();
            StringBuilder line = new StringBuilder();

            if (!dueDate.equals(currentDate)) {
                if (currentDate != null) {
                    line.append('\n');           // blank line between date groups
                }
                line.append('\n')                // blank line after the Reminder header
                        .append("**")
                        .append(dueDate.format(DATE_FMT))
                        .append(relative(dueDate, today))
                        .append("**\n");
            } else {
                line.append('\n');
            }
            line.append(INDENT).append("- ").append(d.getTitle());

            if (sb.length() + line.length() > MAX_BODY) {
                break;
            }
            sb.append(line);
            currentDate = dueDate;
            included++;
        }

        int remaining = batch.size() - included;
        if (remaining > 0) {
            sb.append('\n').append(INDENT).append("- …and ").append(remaining).append(" more");
        }
        return sb.toString();
    }

    private static String relative(LocalDate dueDate, LocalDate today) {
        long days = ChronoUnit.DAYS.between(today, dueDate);
        if (days <= 0) {
            return " · today";
        }
        if (days == 1) {
            return " · tomorrow";
        }
        return " · in " + days + " days";
    }
}
