package com.cometbot.config;

import com.cometbot.discord.SlashCommandListener;
import net.dv8tion.jda.api.JDA;
import net.dv8tion.jda.api.JDABuilder;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration
public class JdaConfig {

    private static final Logger log = LoggerFactory.getLogger(JdaConfig.class);

    /**
     * No gateway intents are requested on purpose. The bot only reads slash command
     * interactions and only writes reminder messages, so it never needs to see channel
     * traffic. That keeps every non-reminder response private and means the app does not
     * need the privileged Message Content intent at all.
     */
    @Bean(destroyMethod = "shutdownNow")
    public JDA jda(@Value("${discord.token:}") String token,
                   SlashCommandListener slashListener) {
        if (token == null || token.isBlank()) {
            log.warn("discord.token is not set - running in REST-only mode (no Discord bot)");
            return null;
        }

        try {
            return JDABuilder.createLight(token)
                    .setActivity(net.dv8tion.jda.api.entities.Activity.playing("UT Dallas deadlines"))
                    .addEventListeners(slashListener)
                    .build();
        } catch (Exception e) {
            log.error("Failed to build JDA client: {}", e.getMessage());
            return null;
        }
    }
}
