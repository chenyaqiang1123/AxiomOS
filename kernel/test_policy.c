#include <assert.h>
#include <stdio.h>
#include "policy.h"
int main(void) {
    assert(axiom_slice(0)==5000000ULL);
    assert(axiom_slice(1)==20000000ULL);
    assert(axiom_slice(2)==5000000ULL);
    assert(axiom_slice(3)==1000000ULL);
    assert(axiom_slice(999)==5000000ULL);
    puts("5 policy assertions passed (native C, not BPF)");
}
