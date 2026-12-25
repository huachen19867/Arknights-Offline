package com.hypergryph.arknights.core.function;

import java.math.BigDecimal;

/** Resolves character-table rarity values to the server's zero-based 0..5 scale. */
public final class CharRarityResolver {
    private CharRarityResolver() {
    }

    public static int resolve(String charId, Object value) {
        if (value instanceof Number) {
            try {
                int rarity = new BigDecimal(value.toString()).intValueExact();
                if (rarity >= 0 && rarity <= 5) {
                    return rarity;
                }
            } catch (NumberFormatException | ArithmeticException ignored) {
                // Fall through to the shared validation error below.
            }
        } else if (value instanceof String) {
            String rarity = ((String) value).trim();
            if (rarity.length() == 1 && rarity.charAt(0) >= '0' && rarity.charAt(0) <= '5') {
                return rarity.charAt(0) - '0';
            }
            if (rarity.length() == 6 && rarity.startsWith("TIER_")) {
                char tier = rarity.charAt(5);
                if (tier >= '1' && tier <= '6') {
                    return tier - '1';
                }
            }
        }

        throw new IllegalArgumentException("Invalid rarity for character " + charId + ": " + value
                + " (expected a number from 0 to 5 or TIER_1 to TIER_6)");
    }
}
