package com.cometbot.discord;

import net.dv8tion.jda.api.entities.channel.middleman.GuildChannel;

/**
 * Adapter over a slash command interaction, so the command implementation stays
 * independent of JDA's event types.
 */
public interface BotContext {

    String guildId();

    String userId();

    /**
     * Replies to the invoker. Always ephemeral: only the person who ran the command
     * can see it.
     */
    void reply(String text);

    /** The file attached to the invocation, or {@code null}. */
    IncomingFile file();

    /** The channel given as an option or mention, or {@code null}. */
    GuildChannel mentionedChannel();
}
