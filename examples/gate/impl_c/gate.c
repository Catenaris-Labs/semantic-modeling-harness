/* The gate written in C. */
#include <stdbool.h>
#include <stddef.h>

enum decision { ALLOW = 0, DENY = 1, ASK = 2 };
enum approval { NONE = 0, GRANTED = 1, REJECTED = 2 };

static enum decision resolve(enum decision d, enum approval a, bool has_agent) {
    if (d != ASK) return d;
    if (a == NONE || !has_agent) return DENY;
    return a == GRANTED ? ALLOW : DENY;
}

bool gate_runs(int decision, int approval, bool has_agent, const bool *guards, size_t guard_count) {
    if (resolve((enum decision)decision, (enum approval)approval, has_agent) != ALLOW) return false;
    for (size_t i = 0; i < guard_count; i++) {
        if (guards[i]) return false;
    }
    return true;
}
