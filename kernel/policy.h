#ifndef AXIOM_POLICY_H
#define AXIOM_POLICY_H
/* Shared deterministic policy logic; slices in nanoseconds. */
static inline unsigned long long axiom_slice(unsigned int phase) {
    switch (phase) {
    case 1: return 20000000ULL; /* compile */
    case 2: return 5000000ULL; /* test */
    case 3: return 1000000ULL; /* wait */
    default: return 5000000ULL; /* plan / unknown */
    }
}
#endif
