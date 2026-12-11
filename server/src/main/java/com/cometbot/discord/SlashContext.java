package com.cometbot.discord;

import net.dv8tion.jda.api.entities.Message;
import net.dv8tion.jda.api.entities.channel.middleman.GuildChannel;
import net.dv8tion.jda.api.events.interaction.command.SlashCommandInteractionEvent;
import net.dv8tion.jda.api.interactions.commands.OptionMapping;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.util.concurrent.TimeUnit;

/**
 * Context for slash commands. Acknowledges the interaction as ephemeral up front so
 * every reply stays private to the user who ran the command, even if extraction takes
 * longer than Discord's 3 second window.
 */
public class SlashContext implements BotContext {

    private static final Logger log = LoggerFactory.getLogger(SlashContext.class);

    private final SlashCommandInteractionEvent event;

    public SlashContext(SlashCommandInteractionEvent event) {
        this.event = event;
        event.deferReply(true).complete();
    }

    @Override
    public String guildId() {
        return event.getGuild().getId();
    }

    @Override
    public String userId() {
        return event.getUser().getId();
    }

    @Override
    public void reply(String text) {
        for (String chunk : DiscordMessages.split(text, DiscordMessages.MAX_LENGTH)) {
            try {
                // The deferred reply only makes the *first* message ephemeral. Every
                // follow-up needs the flag explicitly or it posts publicly.
                event.getHook().sendMessage(chunk).setEphemeral(true).complete();
            } catch (Exception e) {
                log.warn("Failed to send ephemeral reply in guild {}: {}", guildId(), e.getMessage());
                return;
            }
        }
    }

    @Override
    public IncomingFile file() {
        OptionMapping option = event.getOption("file");
        if (option == null) {
            return null;
        }
        Message.Attachment attachment = option.getAsAttachment();
        return new IncomingFile(
                attachment.getFileName(),
                attachment.getContentType(),
                attachment.getSize(),
                () -> attachment.getProxy().download().get(60, TimeUnit.SECONDS));
    }

    @Override
    public GuildChannel mentionedChannel() {
        OptionMapping option = event.getOption("channel");
        return option == null ? null : option.getAsChannel();
    }
}
