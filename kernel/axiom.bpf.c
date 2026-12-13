/* SPDX-License-Identifier: GPL-2.0 */
/* Unverified sched_ext sketch. Pin the target kernel and matching scx headers before testing. */
#include <scx/common.bpf.h>
#include "policy.h"
char _license[] SEC("license") = "GPL";
struct {
    __uint(type, BPF_MAP_TYPE_HASH);
    __uint(max_entries, 4096);
    __type(key, u32);
    __type(value, u32);
} task_phase SEC(".maps");
void BPF_STRUCT_OPS(axiom_enqueue, struct task_struct *p, u64 enq_flags)
{
    u32 key = p->tgid;
    u32 *phase = bpf_map_lookup_elem(&task_phase, &key);
    scx_bpf_dsq_insert(p, SCX_DSQ_GLOBAL, axiom_slice(phase ? *phase : 0), enq_flags);
}
SCX_OPS_DEFINE(axiom_ops,
    .enqueue = (void *)axiom_enqueue,
    .flags = SCX_OPS_SWITCH_PARTIAL,
    .name = "axiom");
