package com.cometbot.discord;

import java.io.InputStream;
import java.util.concurrent.Callable;

/** A file attached to a command, from either a message or a slash command option. */
public record IncomingFile(String fileName, String contentType, long size, Callable<InputStream> opener) {

    public InputStream open() throws Exception {
        return opener.call();
    }
}
