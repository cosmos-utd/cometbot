package com.cometbot.discord;

import com.cometbot.dto.DeadlineRequest;
import com.cometbot.model.Deadline;
import com.cometbot.model.DeadlineTypes;
import com.cometbot.service.DeadlineService;
import com.cometbot.service.ReminderService;
import com.cometbot.service.SettingsService;
import com.cometbot.service.SyllabusService;
import com.cometbot.service.SyllabusTextExtractor;
import net.dv8tion.jda.api.entities.channel.middleman.GuildChannel;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ResponseStatusException;

import java.io.InputStream;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.util.List;

@Component
public class CommandHandler {

    private static final Logger log = LoggerFactory.getLogger(CommandHandler.class);
    private static final DateTimeFormatter DATE_FMT = DateTimeFormatter.ofPattern("EEE, MMM d yyyy");
    private static final String TYPES = String.join("|", DeadlineTypes.ALL);

    private static final String HELP = """
            **CometBot commands** (private to the bot owner)
            `/deadlines` — list upcoming deadlines
            `/help` — show this message
            `/setsyllabus` — attach a PDF/.txt (or paste text) and extract deadlines
            `/scan` — re-extract deadlines from the stored syllabus (keeps ones you added or edited)
            `/adddeadline` — add a deadline by hand
            `/editdeadline` — change a deadline's title, type, or date
            `/deletedeadline` — remove a deadline
            `/setchannel` — where reminders are posted
            `/remind` — send due reminders now (`force:true` to resend)

            Types: %s""".formatted(String.join(", ", DeadlineTypes.ALL));

    private final SyllabusService syllabusService;
    private final DeadlineService deadlineService;
    private final SettingsService settingsService;
    private final ReminderService reminderService;
    private final String discordOwnerId;

    public CommandHandler(SyllabusService syllabusService,
                          DeadlineService deadlineService,
                          SettingsService settingsService,
                          ReminderService reminderService,
                          @Value("${discord.owner-id:}") String discordOwnerId) {
        this.syllabusService = syllabusService;
        this.deadlineService = deadlineService;
        this.settingsService = settingsService;
        this.reminderService = reminderService;
        this.discordOwnerId = discordOwnerId;
    }

    /** Entry point for slash commands. {@code command} is the name without the leading slash. */
    public void handle(BotContext ctx, String command, String args) {
        if (!isOwner(ctx)) {
            log.warn("Refused /{} from user {} in guild {}: not the bot owner",
                    command, ctx.userId(), ctx.guildId());
            ctx.reply("❌ This bot is private.");
            return;
        }

        try {
            switch (command) {
                case "help" -> ctx.reply(HELP);
                case "deadlines" -> handleDeadlines(ctx);
                case "setsyllabus" -> handleSetSyllabus(ctx, args);
                case "scan" -> handleScan(ctx);
                case "adddeadline" -> handleAddDeadline(ctx, args);
                case "editdeadline" -> handleEditDeadline(ctx, args);
                case "deletedeadline" -> handleDeleteDeadline(ctx, args);
                case "setchannel" -> handleSetChannel(ctx);
                case "remind" -> handleRemind(ctx, args);
                default -> { }
            }
        } catch (Exception e) {
            log.warn("Command {} failed in guild {}: {}", command, ctx.guildId(), e.getMessage());
            String message = e instanceof ResponseStatusException rse && rse.getReason() != null
                    ? rse.getReason()
                    : e.getMessage();
            ctx.reply("❌ " + message);
        }
    }

    // ---------- setsyllabus ----------
    private void handleSetSyllabus(BotContext ctx, String text) throws Exception {
        String guildId = ctx.guildId();
        IncomingFile file = ctx.file();

        if (file != null) {
            if (file.size() > SyllabusTextExtractor.MAX_FILE_BYTES) {
                ctx.reply("❌ That file is larger than 10 MB.");
                return;
            }
            ctx.reply("📥 Reading `" + file.fileName() + "` and extracting deadlines...");
            byte[] bytes;
            try (InputStream in = file.open()) {
                bytes = in.readAllBytes();
            }
            ctx.reply(summary(syllabusService.setSyllabusFromFile(
                    guildId, file.fileName(), file.contentType(), bytes)));
            return;
        }

        if (text.isEmpty()) {
            ctx.reply("❌ Attach your syllabus (PDF or .txt) or paste the text in the `text` option.");
            return;
        }
        ctx.reply("📥 Saving syllabus and extracting deadlines...");
        ctx.reply(summary(syllabusService.setSyllabus(guildId, text)));
    }

    // ---------- scan ----------
    private void handleScan(BotContext ctx) {
        ctx.reply("🔍 Re-scanning the stored syllabus...");
        ctx.reply(summary(syllabusService.rescan(ctx.guildId())));
    }

    // ---------- deadlines ----------
    private void handleDeadlines(BotContext ctx) {
        List<Deadline> deadlines = deadlineService.listUpcoming(ctx.guildId());
        if (deadlines.isEmpty()) {
            ctx.reply("📭 No upcoming deadlines. A moderator can load them with `/setsyllabus`.");
            return;
        }
        StringBuilder sb = new StringBuilder("**Upcoming deadlines:**\n");
        deadlines.forEach(d -> sb.append(line(d)));
        ctx.reply(sb.toString());
    }

    // ---------- adddeadline ----------
    private void handleAddDeadline(BotContext ctx, String args) {
        String[] segments = args.split("\\|");
        if (segments.length < 2) {
            ctx.reply("❌ Usage: `Title | YYYY-MM-DD [| " + TYPES + "]`");
            return;
        }
        String title = segments[0].strip();
        LocalDate dueDate = parseDate(segments[1]);
        String type = segments.length > 2 ? segments[2].strip() : null;
        if (title.isEmpty() || dueDate == null) {
            ctx.reply("❌ Invalid title or date. Use `YYYY-MM-DD`.");
            return;
        }
        Deadline d = deadlineService.create(ctx.guildId(), title, type, dueDate, ctx.userId());
        ctx.reply("✅ Added " + line(d));
    }

    // ---------- editdeadline ----------
    private void handleEditDeadline(BotContext ctx, String args) {
        String[] tokens = args.split("\\s+", 3);
        if (tokens.length < 3) {
            ctx.reply("❌ Usage: `id field value` (field = title, type, or date)");
            return;
        }
        Long id = parseId(tokens[0]);
        String value = tokens[2].strip();
        if (id == null || value.isEmpty()) {
            ctx.reply("❌ Invalid id or missing new value.");
            return;
        }

        DeadlineRequest request;
        switch (tokens[1].toLowerCase()) {
            case "title" -> request = new DeadlineRequest(value, null, null);
            case "type" -> request = new DeadlineRequest(null, value, null);
            case "date" -> {
                LocalDate date = parseDate(value);
                if (date == null) {
                    ctx.reply("❌ Invalid date. Use `YYYY-MM-DD`.");
                    return;
                }
                request = new DeadlineRequest(null, null, date);
            }
            default -> {
                ctx.reply("❌ Field must be `title`, `type`, or `date`.");
                return;
            }
        }

        Deadline updated = deadlineService.update(ctx.guildId(), id, request, ctx.userId());
        ctx.reply("✅ Updated " + line(updated));
    }

    // ---------- deletedeadline ----------
    private void handleDeleteDeadline(BotContext ctx, String args) {
        Long id = parseId(args);
        if (id == null) {
            ctx.reply("❌ Usage: `id`");
            return;
        }
        deadlineService.delete(ctx.guildId(), id);
        ctx.reply("🗑️ Deleted deadline `#" + id + "`.");
    }

    // ---------- setchannel ----------
    private void handleSetChannel(BotContext ctx) {
        GuildChannel channel = ctx.mentionedChannel();
        if (channel == null) {
            ctx.reply("❌ Pick a channel (for example `.setchannel` → `#reminders`).");
            return;
        }
        if (ctx.guildId() == null || !ctx.guildId().equals(channel.getGuild().getId())) {
            ctx.reply("❌ That channel is in a different server.");
            return;
        }
        if (!(channel instanceof net.dv8tion.jda.api.entities.channel.concrete.TextChannel)) {
            ctx.reply("❌ Reminders can only be posted to a text channel.");
            return;
        }
        settingsService.setReminderChannel(ctx.guildId(), channel.getId());
        ctx.reply("✅ Reminders will post to " + channel.getAsMention());
    }

    // ---------- remind ----------
    private void handleRemind(BotContext ctx, String args) {
        boolean force = "true".equalsIgnoreCase(args.strip());
        ReminderService.DigestResult result = reminderService.sendDigest(ctx.guildId(), force);

        if (result.failed()) {
            ctx.reply("⚠️ Found " + result.found() + " deadline"
                    + (result.found() == 1 ? "" : "s") + " to remind you about, but could not "
                    + "post: " + result.reason() + ".");
            return;
        }
        if (result.posted() > 0) {
            ctx.reply("✅ Posted one reminder list with " + result.posted() + " deadline"
                    + (result.posted() == 1 ? "" : "s") + ".");
            return;
        }
        if (force) {
            ctx.reply("📭 Nothing is due in the reminder window (today through 3 days out).");
            return;
        }
        ctx.reply("""
                📭 Nothing to send — either nothing is due within 3 days, or those reminders \
                already went out. Run `/remind force:true` to post them again, and check \
                `/setchannel` if you expected a channel.""");
    }

    // ---------- helpers ----------
    /**
     * The bot is single-owner: every command is refused unless it comes from
     * {@code discord.owner-id}. Fails closed when that property is unset.
     */
    private boolean isOwner(BotContext ctx) {
        return !discordOwnerId.isBlank() && discordOwnerId.equals(ctx.userId());
    }

    private String summary(List<Deadline> deadlines) {
        if (deadlines.isEmpty()) {
            return "✅ Saved syllabus. No new deadlines detected "
                    + "(check the text, or add them with `/adddeadline`).";
        }
        StringBuilder sb = new StringBuilder("✅ Saved syllabus — extracted **")
                .append(deadlines.size()).append("** deadlines:\n");
        deadlines.forEach(d -> sb.append(line(d)));
        return sb.toString();
    }

    private static String line(Deadline d) {
        return "`#" + d.getId() + "` " + d.getTitle() + " (" + d.getDeadlineType() + ") — "
                + d.getDueDate().format(DATE_FMT) + "\n";
    }

    private static LocalDate parseDate(String raw) {
        try {
            return LocalDate.parse(raw.strip());
        } catch (Exception e) {
            return null;
        }
    }

    private static Long parseId(String raw) {
        try {
            return Long.parseLong(raw.strip().replaceFirst("^#", ""));
        } catch (Exception e) {
            return null;
        }
    }
}
