package com.hypergryph.arknights.core.function;

import java.math.BigDecimal;

/** Reads character-table phases without changing the numeric player/request format. */
public final class CharPhaseResolver {
    private CharPhaseResolver() {
    }

    public static int resolve(String context, Object value) {
        if (value instanceof Number) {
            try {
                int phase = new BigDecimal(value.toString()).intValueExact();
                if (phase >= 0 && phase <= 2) {
                    return phase;
                }
            } catch (NumberFormatException | ArithmeticException ignored) {
                // Fall through to the shared validation error below.
            }
        } else if (value instanceof String) {
            String phase = ((String) value).trim();
            if (phase.startsWith("PHASE_")) {
                phase = phase.substring(6);
            }
            if (phase.length() == 1 && phase.charAt(0) >= '0' && phase.charAt(0) <= '2') {
                return phase.charAt(0) - '0';
            }
        }
        throw new IllegalArgumentException("Invalid character phase for " + context + ": " + value
                + " (expected a number from 0 to 2 or PHASE_0 to PHASE_2)");
    }
}
