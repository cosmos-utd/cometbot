package com.cometbot.discord;

import jakarta.annotation.PreDestroy;
import net.dv8tion.jda.api.entities.Guild;
import net.dv8tion.jda.api.events.guild.GuildJoinEvent;
import net.dv8tion.jda.api.events.interaction.command.SlashCommandInteractionEvent;
import net.dv8tion.jda.api.events.session.ReadyEvent;
import net.dv8tion.jda.api.hooks.ListenerAdapter;
import net.dv8tion.jda.api.interactions.commands.DefaultMemberPermissions;
import net.dv8tion.jda.api.interactions.commands.OptionMapping;
import net.dv8tion.jda.api.interactions.commands.OptionType;
import net.dv8tion.jda.api.interactions.commands.build.Commands;
import net.dv8tion.jda.api.interactions.commands.build.SlashCommandData;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Slash commands, so responses can be ephemeral (visible only to the person who ran
 * the command). Commands are registered per guild on every ready event, which keeps
 * them available immediately instead of waiting on Discord's global propagation.
 */
@Component
public class SlashCommandListener extends ListenerAdapter {

    private static final Logger log = LoggerFactory.getLogger(SlashCommandListener.class);

    private final CommandHandler commandHandler;
    // Extraction can wait on the AI service for a minute; never block JDA's event thread.
    private final ExecutorService executor = Executors.newVirtualThreadPerTaskExecutor();

    public SlashCommandListener(CommandHandler commandHandler) {
        this.commandHandler = commandHandler;
    }

    @Override
    public void onReady(ReadyEvent event) {
        event.getJDA().getGuilds().forEach(this::register);
    }

    /** Commands are guild-scoped, so a freshly joined guild needs its own registration. */
    @Override
    public void onGuildJoin(GuildJoinEvent event) {
        register(event.getGuild());
    }

    private void register(Guild guild) {
        guild.updateCommands().addCommands(definitions()).queue(
                ok -> log.info("Registered {} slash commands in guild {}", ok.size(), guild.getId()),
                err -> log.warn("Could not register slash commands in guild {} (is the bot "
                        + "installed with the applications.commands scope?): {}",
                        guild.getId(), err.getMessage()));
    }

    @Override
    public void onSlashCommandInteraction(SlashCommandInteractionEvent event) {
        if (event.getGuild() == null) {
            event.reply("CometBot only works inside a server.").setEphemeral(true).queue();
            return;
        }
        executor.execute(() -> {
            try {
                commandHandler.handle(new SlashContext(event), event.getName(), argsFor(event));
            } catch (Exception e) {
                log.warn("Slash command /{} failed in guild {}: {}",
                        event.getName(), event.getGuild().getId(), e.getMessage());
            }
        });
    }

    /**
     * Slash options are typed, but {@link CommandHandler} takes a single argument
     * string. This flattens them into the same compact form the {@code !} commands use.
     */
    private String argsFor(SlashCommandInteractionEvent event) {
        return switch (event.getName()) {
            case "setsyllabus" -> text(event, "text");
            case "adddeadline" -> {
                String type = text(event, "type");
                String base = text(event, "title") + " | " + text(event, "date");
                yield type.isBlank() ? base : base + " | " + type;
            }
            case "editdeadline" -> number(event, "id") + " " + text(event, "field") + " " + text(event, "value");
            case "deletedeadline" -> number(event, "id");
            case "remind" -> bool(event, "force");
            default -> "";
        };
    }

    private static String bool(SlashCommandInteractionEvent event, String option) {
        OptionMapping mapping = event.getOption(option);
        return mapping == null ? "false" : String.valueOf(mapping.getAsBoolean());
    }

    private static String text(SlashCommandInteractionEvent event, String option) {
        OptionMapping mapping = event.getOption(option);
        return mapping == null ? "" : mapping.getAsString().strip();
    }

    private static String number(SlashCommandInteractionEvent event, String option) {
        OptionMapping mapping = event.getOption(option);
        return mapping == null ? "" : String.valueOf(mapping.getAsLong());
    }

    private static List<SlashCommandData> definitions() {
        return List.of(
                ownerOnly("deadlines", "List upcoming deadlines"),
                ownerOnly("help", "Show CometBot commands"),
                ownerOnly("setsyllabus", "Load a syllabus and extract deadlines")
                        .addOption(OptionType.ATTACHMENT, "file", "Syllabus PDF or .txt", false)
                        .addOption(OptionType.STRING, "text", "Pasted syllabus text", false),
                ownerOnly("scan", "Re-extract deadlines from the stored syllabus"),
                ownerOnly("adddeadline", "Add a deadline by hand")
                        .addOption(OptionType.STRING, "title", "Deadline title", true)
                        .addOption(OptionType.STRING, "date", "Due date, YYYY-MM-DD", true)
                        .addOption(OptionType.STRING, "type", "assignment, exam, quiz, project...", false),
                ownerOnly("editdeadline", "Change a deadline")
                        .addOption(OptionType.INTEGER, "id", "Deadline id", true)
                        .addOption(OptionType.STRING, "field", "title, type, or date", true)
                        .addOption(OptionType.STRING, "value", "New value", true),
                ownerOnly("deletedeadline", "Remove a deadline")
                        .addOption(OptionType.INTEGER, "id", "Deadline id", true),
                ownerOnly("setchannel", "Where reminders are posted")
                        .addOption(OptionType.CHANNEL, "channel", "Reminder channel", true),
                ownerOnly("remind", "Send due reminders now")
                        .addOption(OptionType.BOOLEAN, "force", "Resend even if already sent", false));
    }

    /**
     * Hides the command from @everyone in the Discord client. Admins and the server
     * owner still see it (Discord always lets them bypass default permissions), which
     * is why {@link CommandHandler} also enforces the owner id at runtime.
     */
    private static SlashCommandData ownerOnly(String name, String description) {
        return Commands.slash(name, description)
                .setDefaultPermissions(DefaultMemberPermissions.DISABLED);
    }

    @PreDestroy
    void shutdown() {
        executor.shutdownNow();
    }
}
