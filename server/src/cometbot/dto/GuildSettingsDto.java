package cometbot.dto;

import cometbot.model.GuildSettings;

public record GuildSettingsDto(String guildId, String reminderChannelId) {
    public static GuildSettingsDto from(GuildSettings g) {
        return new GuildSettingsDto(g.getGuildId(), g.getReminderChannelId());
    }
}