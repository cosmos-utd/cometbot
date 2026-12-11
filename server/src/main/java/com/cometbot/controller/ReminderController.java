package com.cometbot.controller;

import com.cometbot.service.ReminderService;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

/** Manual reminder trigger, so you don't have to wait for the 30 minute scheduler. */
@RestController
@RequestMapping("/api/guilds/{guildId}/reminders")
public class ReminderController {

    private final ReminderService reminderService;

    public ReminderController(ReminderService reminderService) {
        this.reminderService = reminderService;
    }

    /**
     * Runs the reminder check for one guild right now.
     * <p>
     * {@code force=true} re-sends deadlines whose reminders already went out.
     */
    @PostMapping("/run")
    public Map<String, Object> run(@PathVariable String guildId,
                                   @RequestParam(defaultValue = "false") boolean force) {
        ReminderService.DigestResult result = reminderService.sendDigest(guildId, force);
        Map<String, Object> body = new java.util.LinkedHashMap<>();
        body.put("guildId", guildId);
        body.put("force", force);
        body.put("found", result.found());
        body.put("posted", result.posted());
        body.put("failed", result.failed());
        if (result.reason() != null) {
            body.put("reason", result.reason());
        }
        return body;
    }
}
