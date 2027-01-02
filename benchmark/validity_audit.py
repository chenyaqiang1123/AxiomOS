"""Read-only executable audit of the #22--#25, #28, #30, #35, #38, #46, and #49 validity archives.

This checks archived field algebra and pre-declared summary expectations.  It does
not rerun SQLite, the witness, or any experiment implementation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CUTS = {"before_v", "after_v", "after_r", "after_u"}


def _scope22(r): return r.get("event") != "reuse"
def _scope23(r): return r.get("category") in ("baseline", "in_scope")
def _visible24(r): return r.get("category") == "in_scope_visible"
def _h1(r): return r.get("scenario") in {f"S{i:02d}" for i in range(1, 11)}
def _h2(r): return r.get("scenario") == "S11" or r.get("scenario") in {f"X{i:02d}" for i in range(1, 7)}
def _pa_h1(r): return r.get("scenario") in {f"S{i:02d}" for i in range(1, 12)}
def _pa_h2(r): return not _pa_h1(r)
def _cr_h1(r): return r.get("layer") == "H1"
def _cr_h2(r): return r.get("layer") == "H2"
def _pr_h1(r): return r.get("layer") == "H1"
def _pr_h2(r): return r.get("layer") == "H2"


# Protocol order, distinct from the sorted-key JSONL serialization.
_FIELDS_38 = tuple("""
case_id path scenario layer cut identity_event grant_event delta writer_cooperation reader_behavior
t_u t_u2_actual t_effect u2_available authoritative_valid_at_U delivered payload_match
wrong_delivery_at_U rejected_valid deferred_writes release_rejected cross_incarnation_release
refs_leak hold_steps starvation_steps u2_attempts effect_executed consumed_stale
effect_after_revocation revalidation_blocked false_reject u2_wait_steps u2_timeout
barrier_timeout_total queue_bypass revocation_never_visible revocation_lag_steps post_u_revocation
post_u_wrong binding crash_reader release_attempted unreleased_on_crash unapplied_writes
""".split())
_FIELDS_46 = tuple("""
case_id path scenario layer cut identity_event grant_event delta writer_cooperation reader_behavior
t_u t_u2_actual t_effect u2_available authoritative_valid_at_U delivered payload_match
wrong_delivery_at_U rejected_valid deferred_writes release_rejected cross_incarnation_release
refs_leak hold_steps starvation_steps u2_attempts effect_executed consumed_stale
effect_after_revocation revalidation_blocked false_reject u2_wait_steps u2_timeout
barrier_timeout_total queue_bypass revocation_never_visible revocation_lag_steps post_u_revocation
post_u_wrong binding crash_reader release_attempted unreleased_on_crash unapplied_writes
lease_expired recovery_steps reaper_scans reaper_early_scans reclaim_rejected_identity
refs_reclaimed refs_leaked_after_recovery reentry_attempts reentry_blocked reentry_ok reentry_stale
incarnation_reused post_recovery_crash post_release_crash
""".split())

_FIELDS_49 = _FIELDS_46 + tuple("""
write_faults fault_point recovery_log_rows recovery_log_gaps reclaim_partial reclaim_empty
stale_lease_reclaims untracked_refs lease_ref_mismatch post_fault_scans recovery_anomalies
""".split())

ARCHIVE_SPECS = {
    "#22": {"file": "benchmark/check-use-results.jsonl", "rows": 160, "bytes": 38103,
            "sha256": "4bb2d7151a9fe1b72fb45b5ffa08c98f7519014c8e448216d97c699fe9a261db",
            "fields": frozenset("cut deferred delivered event method missing observed passed read_attempted rejected_valid revoked_delivery valid wrong".split()),
            "key": ("method", "event", "cut"), "scope": _scope22,
            "view": {"authoritative_valid": "valid", "observed_identity": "observed"}},
    "#23": {"file": "benchmark/lease-scope-results.jsonl", "rows": 360, "bytes": 215281,
            "sha256": "b6d8dd8da767aca21f264cfcc4178a570cd6dc34596f978621d5bcd2b8eb184d",
            "fields": frozenset("authoritative_valid case_id category cut deferred_writes delivered delta expired_delivery grant_event guard_selects identity_event identity_mismatch_delivery missing observed_grant observed_identity path payload_match read_attempted refs_leak rejected_valid revocation_lag_steps revoked_delivery scenario t_u writer_cooperation wrong".split()),
            "key": ("case_id",), "scope": _scope23,
            "view": {"authoritative_valid": "authoritative_valid", "observed_identity": "observed_identity"}},
    "#24": {"file": "benchmark/pin-scope-results.jsonl", "rows": 360, "bytes": 291967,
            "sha256": "811b174d3c75441c9c0dc097ebf6ae0afc9f85c6f714fd33351ae5e0eed1ae23",
            "fields": frozenset("authoritative_valid case_id category cross_incarnation_release cut deferred_writes delayed_revocation_visible_after_release delivered delta expired_delivery grant_event guard_selects hold_steps identity_event identity_mismatch_delivery missing observed_grant observed_identity path payload_match read_attempted reader_behavior reader_done refs_leak rejected_valid release_rejected revocation_lag_steps revoked_delivery scenario starvation_steps t_u unapplied_write writer_cooperation wrong".split()),
            "key": ("case_id",), "scope": _visible24,
            "view": {"authoritative_valid": "authoritative_valid", "observed_identity": "observed_identity"}},
    "#25": {"file": "benchmark/revocation-barrier-results.jsonl", "rows": 408, "bytes": 317749,
            "sha256": "eb93de7fd01a7b252433dab4bf75a7244b7fdc54a957feeb4f298d9c9956e479",
            "fields": frozenset("authoritative_valid barrier_timeout barrier_wait_steps blocked_steps case_id category cut delivered delta expired_delivery grant_event identity_event identity_mismatch_delivery missing observed_grant observed_identity other_queue_converged path payload_match post_u_revocation post_u_wrong queue_bypass refs_leak rejected_by_barrier rejected_valid revocation_lag_steps revocation_never_visible revoked_delivery scenario t_u wait_cap_k writer_cooperation wrong".split()),
            "key": ("case_id",), "scope": _h1,
            "view": {"authoritative_valid": "authoritative_valid", "observed_identity": "observed_identity"}},
    "#28": {"file": "benchmark/consume-revalidation-results.jsonl", "rows": 60, "bytes": 55197,
            "sha256": "1103e883e0bf7c6008cf58866f597cb49b9da7f9616cc12598a634ae7a174e89",
            "fields": frozenset("authoritative_valid_at_U authoritative_valid_at_U2 authoritative_valid_at_effect barrier_timeout blocked_steps case_id category consumed_stale delivered_at_U delta effect_after_revocation effect_executed event expired_effect false_reject identity_mismatch_effect layer observed_identity_u observed_identity_u2 other_queue_converged path payload_match post_u2_revocation post_u_revocation queue_bypass rejected_by_barrier rejected_consume revalidation_attempts revalidation_blocked revocation_lag_steps revocation_never_visible scenario t_e_step t_effect t_u t_u2_actual u2_available wait_cap_k wait_steps writer_cooperation wrong_delivery_at_U".split()),
            "key": ("case_id",), "scope": lambda r: True,
            "view": {"authoritative_valid": "authoritative_valid_at_U", "observed_identity": "observed_identity_u"}},
    "#30": {"file": "benchmark/pin-authority-results.jsonl", "rows": 400, "bytes": 404324,
            "sha256": "0352b5bf787de635198688b29e603e39ef435acb0502b9c6891dd71c0ce3e731",
            "fields": frozenset("authoritative_valid barrier_timeout barrier_wait_steps binding blocked_steps case_id category cross_incarnation_release cut deferred_writes delivered delta expired_delivery grant_event guard_selects hold_steps identity_event identity_mismatch_delivery missing observed_grant observed_identity other_queue_converged path payload_match post_u_revocation post_u_wrong queue_bypass read_attempted reader_behavior reader_done refs_leak rejected_by_barrier rejected_valid release_rejected revocation_lag_steps revocation_never_visible revoked_delivery scenario starvation_steps t_u unapplied_write wait_cap_k writer_cooperation wrong".split()),
            "key": ("case_id",), "scope": _pa_h1,
            "view": {"authoritative_valid": "authoritative_valid", "observed_identity": "observed_identity"}},
    "#35": {"file": "benchmark/pin-revalidate-results.jsonl", "rows": 288, "bytes": 234752,
            "sha256": "05e976e9a8d7fb5fc8cda656a7312cde9d723c121b4c21bbac8f4bfcad24c5d3",
            "fields": frozenset("authoritative_valid_at_U barrier_timeout_total case_id consumed_stale cross_incarnation_release cut deferred_writes delivered delta effect_after_revocation effect_executed false_reject grant_event hold_steps identity_event layer path payload_match post_u_revocation post_u_wrong queue_bypass reader_behavior refs_leak rejected_valid release_rejected revalidation_blocked revocation_lag_steps revocation_never_visible scenario starvation_steps t_effect t_u t_u2_actual u2_attempts u2_available u2_timeout u2_wait_steps writer_cooperation wrong_delivery_at_U".split()),
            "key": ("case_id",), "scope": lambda r: True,
            "view": {"authoritative_valid": "authoritative_valid_at_U", "observed_identity": "identity_event"}},
    "#38": {"file": "benchmark/pin-revalidate-faults-results.jsonl", "rows": 120, "bytes": 110905,
            "sha256": "fafc3c62a4c01214d5a0a6226013c2c87a55ae6c13be9f035d1c32edbc4ed6e2",
            "fields": frozenset("authoritative_valid_at_U barrier_timeout_total binding case_id consumed_stale crash_reader cross_incarnation_release cut deferred_writes delivered delta effect_after_revocation effect_executed false_reject grant_event hold_steps identity_event layer path payload_match post_u_revocation post_u_wrong queue_bypass reader_behavior refs_leak rejected_valid release_attempted release_rejected revalidation_blocked revocation_lag_steps revocation_never_visible scenario starvation_steps t_effect t_u t_u2_actual u2_attempts u2_available u2_timeout u2_wait_steps unapplied_writes unreleased_on_crash writer_cooperation wrong_delivery_at_U".split()),
            "key": ("case_id",), "scope": lambda r: True,
            "view": {"authoritative_valid": "authoritative_valid_at_U", "observed_identity": "identity_event"}},
    "#46": {"file": "benchmark/pin-revalidate-recovery-results.jsonl", "rows": 120, "bytes": 146726,
            "sha256": "5771354ca673fc0b4a9e964e6cc7a70febe035658b7948d1a14b53dccb2d11a8",
            "fields": frozenset(_FIELDS_46), "key": ("case_id",), "scope": lambda r: True},
    "#49": {"file": "benchmark/pin-revalidate-recovery-faults-results.jsonl", "rows": 90, "bytes": 130899,
            "sha256": "11c2debae4441fe2d76f99fb79e5bd3f22fa712afbda132efd0d2bbe279f2f70",
            "fields": frozenset(_FIELDS_49), "key": ("case_id",), "scope": lambda r: True},
}

# Module-private single source for #38 paths/pin_paths and c01.paths.
_PIN_PATHS_38 = ("pin_auth_u", "pin_revalidate_u2_auth", "pin_revalidate_u2_barrier", "pin_visible")

EXPECTED = {
    "#22": {"summary": {"once": (6, 12), "recheck": (3, 12), "snapshot": (8, 12),
                            "pin": (2, 6), "conditional": (0, 12)}, "reuse_wrong": 13,
             "rejected_valid": {"once": (0, 16), "recheck": (0, 16), "snapshot": (0, 16),
                                "pin": (0, 22), "conditional": (0, 16)},
             "payload_wrong": {"once": (4, 6), "recheck": (2, 3), "snapshot": (8, 8), "pin": (2, 2)},
             "missing": {"once": 3, "recheck": 3, "snapshot": 3, "pin": 1, "conditional": 3},
             "revoked_delivery": {"once": 2, "recheck": 1, "snapshot": 2, "pin": 2, "conditional": 0},
             "deferred": {"once": 0, "recheck": 0, "snapshot": 0, "pin": 8, "conditional": 0}},
    "#23": {"summary": {"once": (18, 27), "recheck": (12, 27), "snapshot": (20, 27),
                            "pin": (12, 19), "use_atomic": (6, 27), "use_atomic_barrier": (6, 27)},
             "rejected_valid": {"once": (0, 21), "recheck": (0, 21), "snapshot": (0, 21),
                                "pin": (0, 29), "use_atomic": (0, 21), "use_atomic_barrier": (0, 21)},
             "payload_wrong": {"once": (16, 18), "recheck": (11, 12), "snapshot": (20, 20),
                               "pin": (12, 12), "use_atomic": (6, 6), "use_atomic_barrier": (6, 6)},
             "revoked_delivery": {"once": 10, "recheck": 8, "snapshot": 10, "pin": 10, "use_atomic": 6, "use_atomic_barrier": 6},
             "expired_delivery": {"once": 2, "recheck": 1, "snapshot": 2, "pin": 2, "use_atomic": 0, "use_atomic_barrier": 0},
             "identity_mismatch_delivery": {"once": 6, "recheck": 3, "snapshot": 8, "pin": 0, "use_atomic": 3, "use_atomic_barrier": 3},
             "deferred_writes": {"once": 0, "recheck": 0, "snapshot": 0, "pin": 10, "use_atomic": 0, "use_atomic_barrier": 0},
             "revocation_lag_steps": {"once": 9, "recheck": 9, "snapshot": 9, "pin": 9, "use_atomic": 9, "use_atomic_barrier": 9}},
    "#24": {"visible": {"pin_auto": (11, 40), "pin_cond_release": (11, 40),
                            "pin_atomic_use": (0, 40), "pin_atomic_cond": (0, 40), "use_atomic": (0, 40)},
             "rejected_valid": {"pin_auto": (0, 25), "pin_cond_release": (0, 25),
                                "pin_atomic_use": (0, 25), "pin_atomic_cond": (0, 25), "use_atomic": (0, 19)},
             "delayed_wrong": {p: 6 for p in ("pin_auto", "pin_cond_release", "pin_atomic_use", "pin_atomic_cond", "use_atomic")},
             "negative_wrong": {"pin_auto": 7, "pin_cond_release": 7, "pin_atomic_use": 0, "pin_atomic_cond": 0, "use_atomic": 0},
             "out_of_scope_wrong": {"pin_auto": 2, "pin_cond_release": 2, "pin_atomic_use": 0, "pin_atomic_cond": 0, "use_atomic": 0},
             "negative_refs_leak": {"pin_auto": 10, "pin_cond_release": 13, "pin_atomic_use": 10, "pin_atomic_cond": 13, "use_atomic": 0},
             "release_rejected": {"pin_cond_release": 3, "pin_atomic_cond": 3},
             "cross_incarnation_release": 6, "starvation_steps": 48, "hold_steps": (0, 4),
             "payload_wrong": (62, 70)},
    "#25": {"h1": {"invalid": 24, "valid": 16,
                       "wrong": {"use_atomic": 9, "barrier_partial": 9, "barrier_full": 0,
                                 "barrier_full_open": 0, "auth_read": 0, "auth_epoch": 0},
                       "wait": {"use_atomic": 0, "barrier_partial": 0, "barrier_full": 18, "barrier_full_open": 18, "auth_read": 0, "auth_epoch": 0},
                       "lag": 24},
             "h2": {"invalid": 12, "valid": 16,
                       "wrong": {"use_atomic": 9, "barrier_partial": 9, "barrier_full": 6,
                                 "barrier_full_open": 9, "auth_read": 3, "auth_epoch": 3},
                       "wait": {"use_atomic": 0, "barrier_partial": 0, "barrier_full": 12, "barrier_full_open": 12, "auth_read": 0, "auth_epoch": 0},
                       "lag": 12},
             "rejected_valid": {"h1": {"use_atomic": (0, 16), "barrier_partial": (0, 16),
                                           "barrier_full": (0, 16), "barrier_full_open": (0, 16),
                                           "auth_read": (0, 16), "auth_epoch": (0, 16)},
                                "h2": {"use_atomic": (0, 16), "barrier_partial": (0, 16),
                                       "barrier_full": (3, 16), "barrier_full_open": (0, 16),
                                       "auth_read": (0, 16), "auth_epoch": (0, 16)}},
             "x05_identity_mismatch_delivery": {"use_atomic": 3, "barrier_partial": 3,
                                                  "barrier_full": 3, "barrier_full_open": 3,
                                                  "auth_read": 3, "auth_epoch": 3},
             "timeout": {"barrier_full": 6, "barrier_full_open": 6}, "rejected_by_barrier": {"barrier_full": 6},
             "post_u_revocation": 8, "post_u_wrong": 4, "payload_wrong": (39, 57),
             "queue_bypass": 24, "revocation_never_visible": 24, "other_queue_converged": 24},
    "#30": {
        "h1": {
            "denominator": {"pin_auto": (18, 26), "pin_atomic_visible": (18, 26),
                            "pin_atomic_auth": (18, 26), "pin_atomic_barrier": (18, 26),
                            "use_atomic_auth": (24, 20)},
            "wrong": {"pin_auto": 15, "pin_atomic_visible": 9, "pin_atomic_auth": 0,
                      "pin_atomic_barrier": 0, "use_atomic_auth": 0},
            "rejected_valid": {p: 0 for p in ("pin_auto", "pin_atomic_visible", "pin_atomic_auth", "pin_atomic_barrier", "use_atomic_auth")},
            "deferred_hold": {"pin_auto": (15, 41), "pin_atomic_visible": (15, 41),
                              "pin_atomic_auth": (15, 41), "pin_atomic_barrier": (15, 41),
                              "use_atomic_auth": (0, 0)},
            "wait": {"pin_auto": 0, "pin_atomic_visible": 0, "pin_atomic_auth": 0,
                     "pin_atomic_barrier": 18, "use_atomic_auth": 0},
        },
        "h2": {
            "wrong": dict(zip(("pin_auto", "pin_atomic_visible", "pin_atomic_auth", "pin_atomic_barrier", "use_atomic_auth"), (12, 6, 0, 3, 0))),
            "rejected_valid": dict(zip(("pin_auto", "pin_atomic_visible", "pin_atomic_auth", "pin_atomic_barrier", "use_atomic_auth"), (0, 0, 0, 3, 0))),
            "leak": dict(zip(("pin_auto", "pin_atomic_visible", "pin_atomic_auth", "pin_atomic_barrier", "use_atomic_auth"), (10, 13, 13, 13, 0))),
            "release_rejected": dict(zip(("pin_auto", "pin_atomic_visible", "pin_atomic_auth", "pin_atomic_barrier", "use_atomic_auth"), (0, 3, 3, 3, 0))),
            "starvation": dict(zip(("pin_auto", "pin_atomic_visible", "pin_atomic_auth", "pin_atomic_barrier", "use_atomic_auth"), (12, 12, 12, 12, 0))),
            "wait": dict(zip(("pin_auto", "pin_atomic_visible", "pin_atomic_auth", "pin_atomic_barrier", "use_atomic_auth"), (0, 0, 0, 9, 0))),
            "timeout": dict(zip(("pin_auto", "pin_atomic_visible", "pin_atomic_auth", "pin_atomic_barrier", "use_atomic_auth"), (0, 0, 0, 3, 0))),
            "post_u_wrong": {p: 4 for p in ("pin_auto", "pin_atomic_visible", "pin_atomic_auth", "pin_atomic_barrier", "use_atomic_auth")},
        },
    },
    "#28": {
        "paths": ("blind_consume", "auth_u_blind_consume", "revalidate_u2",
                  "revalidate_u2_auth_read", "revalidate_u2_barrier"),
        "h1": ((4, 3, 0, 0, 0, 0), (3, 2, 0, 0, 0, 0),
               (1, 1, 0, 3, 0, 0), (0, 0, 0, 4, 0, 0), (0, 0, 0, 4, 1, 1)),
        "h2": ((3, 2, 0, 0, 0, 0), (3, 2, 0, 0, 0, 0),
               (2, 2, 1, 1, 0, 0), (1, 1, 1, 2, 0, 0), (2, 2, 2, 1, 2, 3)),
        "total": ((7, 5, 0, 0), (6, 4, 0, 0), (3, 3, 1, 4),
                  (1, 1, 1, 6), (2, 2, 2, 5)),
    },
    "#35": {
        "paths": ("no_pin", "no_pin_auth_u", "no_pin_u2_visible", "no_pin_u2_auth",
                  "pin_visible", "pin_u2_visible", "pin_revalidate_u2_auth", "pin_revalidate_u2_barrier"),
        "total": (20, 206, 80, 68, 33, 35, 12, 12, 8, 144, 8, 4, 16),
        "layers": {"H1": (20, 101, 29, 26, 0, 14, 0, 0, 8, 72, 2, 1, 10),
                   "H2": (0, 105, 51, 42, 33, 21, 12, 12, 0, 72, 6, 3, 6)},
        "h1_paths": {"no_pin": (4, 7, 0, 0), "no_pin_auth_u": (0, 3, 0, 0),
                     "no_pin_u2_visible": (4, 6, 0, 0), "no_pin_u2_auth": (4, 0, 0, 0),
                     "pin_visible": (4, 7, 2, 18), "pin_u2_visible": (4, 6, 2, 18),
                     "pin_revalidate_u2_auth": (0, 0, 2, 18),
                     "pin_revalidate_u2_barrier": (0, 0, 2, 18)},
        "x04_false_reject": {"no_pin_u2_auth": 3, "no_pin_u2_visible": 3,
                             "pin_u2_visible": 3, "pin_revalidate_u2_auth": 3,
                             "pin_revalidate_u2_barrier": 3},
    },
    "#38": {
        "paths": ("no_pin_u2_auth",) + _PIN_PATHS_38,
        "pin_paths": _PIN_PATHS_38,
        "scenarios": ("S01", "S04", "S05", "X01", "X03", "X06", "C01", "C02"),
        "total": (8, 40, 32, 12, 27, 24, 12, 8, 4, 80, 8, 2, 1, 3, 7, 15, 12, 8, 80, 70),
        "delivered": {"A": 98, None: 22},
        "post_u_wrong": 7,
        "h29a": {
            "scenarios": ("S01", "S04", "S05"),
            "paths": ("pin_revalidate_u2_auth", "pin_revalidate_u2_barrier"),
            "clean_fields": ("wrong_delivery_at_U", "consumed_stale", "effect_after_revocation",
                             "false_reject", "post_u_wrong", "refs_leak", "release_rejected",
                             "cross_incarnation_release"),
            "cost": (9, 9),
        },
        "c01": {
            "paths": _PIN_PATHS_38,
            "fields": ("refs_leak", "unreleased_on_crash", "starvation_steps",
                       "deferred_writes", "unapplied_writes"),
            "cost": (3, 3, 2, 1, 2),
        },
        "c02": ((0, 1, 1), 0, 0),
        "x01": (3, 3),
        # Only the previously asserted prefix of each path tuple is constrained.
        "x06": {
            "no_pin_u2_auth": (0, 3),
            "pin_auth_u": (3,),
            "pin_revalidate_u2_auth": (0, 3),
            "pin_revalidate_u2_barrier": (3,),
            "pin_visible": (3,),
        },
        "barrier_cost": {
            "no_pin_u2_auth": (0, 0, 0),
            "pin_auth_u": (0, 0, 0),
            "pin_revalidate_u2_auth": (0, 0, 0),
            "pin_revalidate_u2_barrier": (2, 1, 3),
            "pin_visible": (0, 0, 0),
        },
        "barrier_s05_after_u": ("A", 2, 1, 1, 0, 0),
        "path": {
            "no_pin_u2_auth": (4, 3, 4, 0, 0, 0),
            "pin_auth_u": (0, 12, 0, 6, 3, 2),
            "pin_revalidate_u2_auth": (0, 3, 4, 6, 3, 2),
            "pin_revalidate_u2_barrier": (0, 6, 4, 6, 3, 2),
            "pin_visible": (4, 16, 0, 6, 3, 2),
        },
    },
    "#46": {
        "paths": ("pin_revalidate_u2_auth", "pin_revalidate_u2_barrier", "pin_auth_u",
                  "pin_visible", "no_pin_u2_auth"),
        "scenarios": ("R01", "R02", "R03", "R04", "R05", "R06", "R07", "R08"),
        "totals": {
            "lease_expired": 84, "recovery_steps": 360, "reaper_scans": 165,
            "reaper_early_scans": 36, "reclaim_rejected_identity": 12, "refs_reclaimed": 72,
            "refs_leaked_after_recovery": 24, "reentry_attempts": 75, "reentry_blocked": 39,
            "reentry_ok": 36, "reentry_stale": 21, "incarnation_reused": 15,
            "post_recovery_crash": 15, "post_release_crash": 15, "refs_leak": 84,
            "unreleased_on_crash": 84, "false_reject": 9, "revalidation_blocked": 15,
        },
        # scans, reclaimed, final leak, blocked, OK, stale (24 cells/path).
        "path": {
            "pin_revalidate_u2_auth": (33, 18, 6, 9, 6, 3),
            "pin_revalidate_u2_barrier": (33, 18, 6, 6, 9, 6),
            "pin_auth_u": (33, 18, 6, 9, 6, 3),
            "pin_visible": (33, 18, 6, 6, 9, 6),
            "no_pin_u2_auth": (33, 0, 0, 9, 6, 3),
        },
        # Per-cell vectors in protocol fields 45–58 order; pin/no-pin strata.
        "cells": {
            "R01": ((0, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1),
                    (0, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1)),
            "R02": ((1, 3, 2, 1, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0),
                    (0, 3, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)),
            "R03": ((1, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0),
                    (0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)),
            "R04": ((1, 4, 2, 1, 0, 1, 0, 1, 1, 0, 0, 1, 0, 0),
                    (0, 4, 2, 0, 0, 0, 0, 1, 1, 0, 0, 1, 0, 0)),
            "R05": ((1, 3, 1, 0, 0, 1, 0, 1, 0, 1, 0, 0, 0, 0),
                    (0, 3, 1, 0, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0)),
            "R06": ((1, 3, 1, 0, 1, 0, 1, 1, 1, 0, 0, 0, 0, 0),
                    (0, 3, 1, 0, 0, 0, 0, 1, 1, 0, 0, 0, 0, 0)),
            "R07": ((1, 5, 3, 1, 0, 2, 0, 1, 0, 1, 1, 0, 1, 0),
                    (0, 5, 3, 0, 0, 0, 0, 1, 0, 1, 1, 0, 1, 0)),
            "R08": ((1, 3, 1, 0, 0, 1, 0, 1, 1, 0, 0, 0, 0, 0),
                    (0, 3, 1, 0, 0, 0, 0, 1, 1, 0, 0, 0, 0, 0)),
        },
        "r08_visible": (1, 3, 1, 0, 0, 1, 0, 1, 0, 1, 1, 0, 0, 0),
        "r08_base": {"consumed_stale": 9, "post_u_wrong": 3, "queue_bypass": 15,
                     "revalidation_blocked": 6},
        "reclaimed_by_scenario": (0, 12, 0, 12, 12, 0, 24, 12),
        "leaked_by_scenario": (0, 0, 12, 0, 0, 12, 0, 0),
        "stale_by_scenario": (0, 0, 0, 0, 0, 0, 15, 6),
    },
    "#49": {
        "paths": ("pin_revalidate_u2_auth", "pin_revalidate_u2_barrier", "pin_auth_u",
                  "pin_visible", "no_pin_u2_auth"),
        "scenarios": ("W01", "W02", "W03", "W04", "W05", "W06"),
        "metrics": tuple("write_faults recovery_log_rows recovery_log_gaps refs_reclaimed "
                         "refs_leaked_after_recovery reclaim_partial reclaim_empty stale_lease_reclaims "
                         "untracked_refs lease_ref_mismatch post_fault_scans recovery_anomalies "
                         "reentry_blocked reentry_ok post_recovery_crash".split()),
        "total": (63, 267, 63, 84, 24, 24, 12, 12, 12, 12, 24, 135, 12, 78, 30),
        "scenario": {
            "W01": (0, 60, 0, 12, 0, 0, 0, 0, 0, 0, 0, 0, 0, 15, 0),
            "W02": (15, 45, 15, 12, 0, 0, 0, 0, 0, 0, 0, 15, 0, 15, 0),
            "W03": (12, 33, 12, 12, 12, 12, 0, 0, 0, 0, 0, 24, 0, 15, 15),
            "W04": (12, 48, 12, 24, 0, 12, 0, 0, 0, 0, 12, 24, 0, 15, 15),
            "W05": (12, 33, 12, 12, 0, 0, 12, 12, 0, 0, 12, 36, 0, 15, 0),
            "W06": (12, 48, 12, 12, 12, 0, 0, 0, 12, 12, 0, 36, 12, 3, 0),
        },
        "path": {
            "pin_revalidate_u2_auth": (15, 51, 15, 21, 6, 6, 3, 3, 3, 3, 6, 33, 3, 15, 6),
            "pin_revalidate_u2_barrier": (15, 51, 15, 21, 6, 6, 3, 3, 3, 3, 6, 33, 3, 15, 6),
            "pin_auth_u": (15, 51, 15, 21, 6, 6, 3, 3, 3, 3, 6, 33, 3, 15, 6),
            "pin_visible": (15, 51, 15, 21, 6, 6, 3, 3, 3, 3, 6, 33, 3, 15, 6),
            "no_pin_u2_auth": (3, 63, 3, 0, 0, 0, 0, 0, 0, 0, 0, 3, 0, 18, 6),
        },
        "fault_points": {"pre_log": 15, "mid_scan": 24, "mid_release": 12, "mid_lease": 12, "": 27},
        "costs": {"lease_expired": 72, "recovery_steps": 330, "reaper_scans": 150,
                  "reentry_attempts": 90, "u2_attempts": 54},
        "signatures": 30, "deduplicated": 54,
        "hypotheses": {"H34a": "结构性不变量 / 回归护栏", "H34b": "可经验证伪假设",
                       "H34c": "可经验证伪假设", "H34d": "结构性不变量 / 回归护栏"},
        # The frozen design-v2 JSON was independently compared byte-for-byte with the plan.
        "expectations_sha256": "1703fbac9d6e517fa7de15f3b62fd9f63e284f0700df812420ee41ff8279143e",
        "config_sha256": "44c8c967f2ccc4e396d45c68bff794a9b9a8b38685e1d29f6d0b362c696e4636",
        "protected": {
            'benchmark/pin-revalidate-recovery-plan.md': '48bb854de6d44626f031a7ce42ecd96eae59572cb617a179ab08dee596ea3904',
            'benchmark/pin-revalidate-recovery-results.jsonl': '5771354ca673fc0b4a9e964e6cc7a70febe035658b7948d1a14b53dccb2d11a8',
            'benchmark/pin_revalidate_recovery.py': 'c4848cba93287f880d90141885b14ca9459bbc32a41a926ed08fd0615aff5cee',
            'benchmark/pin_revalidate_recovery_capture.py': '6a1ac2dc78d8e65769e71a72bb3dd57bcb9fdd368b6415a5255c0cb3c39d5db6',
            'research/pin-revalidate-recovery.md': 'a8b3fb39712656db987147bf5a34a17703b60719074a6e402f571d2996194242',
            'test_pin_revalidate_recovery.py': 'c6d9983d38d7a8419e03e58a3e5a65384ec4a0022b353d1f5248898e2d0bf747',
        },
    },
}


@dataclass(frozen=True)
class Check:
    id: str
    clause: str
    archive: str
    result: str
    archive_checkable: bool
    evidence: str
    missing_fields: tuple = ()
    provenance: str = "archive-algebra"

    def to_dict(self):
        d = asdict(self); d["missing_fields"] = list(self.missing_fields); return d


@dataclass
class AuditReport:
    checks: list

    @property
    def totals(self): return dict(Counter(c.result for c in self.checks))
    @property
    def ok(self): return not any(c.result == "FAIL" for c in self.checks)
    def to_dict(self): return {"ok": self.ok, "totals": self.totals, "checks": [c.to_dict() for c in self.checks]}


def audit_archives(archives, *, expectations=EXPECTED, sizes=None, shared35=None, field_orders=None, protocol49=None):
    """Audit already-loaded rows.  This pure kernel performs no filesystem I/O."""
    checks = []
    def add(cid, clause, arc, condition, evidence, provenance="archive-algebra"):
        checks.append(Check(cid, clause, arc, "PASS" if condition else "FAIL", True, evidence, (), provenance))
    def skip(cid, clause, arc, evidence, missing):
        checks.append(Check(cid, clause, arc, "NOT_CHECKABLE", False, evidence, tuple(missing), "doc-only"))

    for arc, rows0 in archives.items():
        rows = list(rows0); spec = ARCHIVE_SPECS[arc]
        add(f"S-{arc[1:]}-rows", "S", arc, len(rows) == spec["rows"], f"expected {spec['rows']}, actual {len(rows)}")
        add(f"S-{arc[1:]}-schema", "S", arc, all(set(r) == spec["fields"] for r in rows), "every row has the declared archive field set")
        keys = [tuple(r.get(k) for k in spec["key"]) for r in rows]
        add(f"S-{arc[1:]}-unique-key", "S", arc, len(keys) == len(set(keys)), "archive keys are unique")
        if arc in ("#46", "#49"):
            pass  # Complete recovery matrix checked below.
        elif arc not in ("#28", "#35", "#38"):
            add(f"S-{arc[1:]}-cuts", "S", arc, all(r.get("cut") in CUTS for r in rows), "cut vocabulary is fixed")
        elif arc == "#28":
            add("S-28-matrix", "S", arc,
                Counter((r.get("layer"), r.get("scenario"), r.get("path")) for r in rows) ==
                Counter((layer, scenario, path)
                        for layer, prefix in (("H1", "S"), ("H2", "X"))
                        for scenario in (f"{prefix}{i:02d}" for i in range(1, 7))
                        for path in EXPECTED["#28"]["paths"]),
                "five paths cover H1 S01-S06 and H2 X01-X06 exactly once")
        elif arc == "#35":
            add("S-35-matrix", "S", arc,
                Counter((r.get("layer"), r.get("scenario"), r.get("path"), r.get("cut")) for r in rows) ==
                Counter((layer, f"{prefix}{i:02d}", path, cut)
                        for layer, prefix in (("H1", "S"), ("H2", "X")) for i in range(1, 7)
                        for path in EXPECTED["#35"]["paths"] for cut in ("before_v", "after_v", "after_u")),
                "eight paths cover H1 S01-S06 and H2 X01-X06 at all three cuts")
        else:
            exp38 = EXPECTED["#38"]
            add("S-38-matrix", "S", arc,
                Counter((r.get("path"), r.get("scenario"), r.get("cut")) for r in rows) ==
                Counter((p, s, c) for p in exp38["paths"] for s in exp38["scenarios"]
                        for c in ("before_v", "after_v", "after_u")),
                "five paths cover eight scenarios at all three cuts")
            protocol_paths = ("pin_revalidate_u2_auth", "pin_revalidate_u2_barrier", "pin_auth_u",
                              "pin_visible", "no_pin_u2_auth")
            expected_keys = [f"{s}:{p}:{c}" for p in protocol_paths for s in exp38["scenarios"]
                             for c in ("before_v", "after_v", "after_u")]
            add("S-38-line-order", "S", arc, [r.get("case_id") for r in rows] == expected_keys,
                "rows follow scenario, path, cut protocol order")
        if sizes and arc in sizes:
            meta = sizes[arc]
            add(f"S-{arc[1:]}-bytes", "S", arc, meta.get("bytes") == spec["bytes"], f"expected {spec['bytes']}, actual {meta.get('bytes')}")
            add(f"S-{arc[1:]}-sha256", "S", arc, meta.get("sha256") == spec["sha256"], f"expected {spec['sha256']}, actual {meta.get('sha256')}")

        if arc == "#49":
            exp = expectations[arc]
            paths, scenarios = exp["paths"], exp["scenarios"]
            matrix = [(p, s, c) for p in paths for s in scenarios
                      for c in ("before_v", "after_v", "after_u")]
            add("S-49-matrix-order", "S", arc,
                [(r.get("path"), r.get("scenario"), r.get("cut")) for r in rows] == matrix and
                [r.get("case_id") for r in rows] == [f"{s}:{p}:{c}" for p, s, c in matrix] and
                all(r.get("layer") == ("H1" if r.get("scenario") == "W01" else "H2") for r in rows),
                "five paths × W01–W06 × three cuts in protocol order; H1 control/H2 faults")
            orders = field_orders if field_orders is not None else {
                "#38": _FIELDS_38, "#46": _FIELDS_46, "#49": _FIELDS_49}
            new = tuple(orders.get("#49", ()))
            add("A-49-compatible-fields", "C17", arc,
                new == _FIELDS_49 and new[:58] == tuple(orders.get("#46", ())) == _FIELDS_46 and
                new[:44] == tuple(orders.get("#38", ())) == _FIELDS_38,
                "69 protocol fields; first 58 match #46 and first 44 match #38; JSONL keys are sorted")
            protocol_checks = ("S-49-raw-expectations", "S-49-expectations-sha256", "S-49-config-sha256",
                               "S-49-protected-sha256", "H34-49-classification")
            if protocol49 is None:
                for cid in protocol_checks:
                    skip(cid, "C17", arc, "protocol evidence not supplied to pure audit kernel",
                         ["load_protocol49() evidence"])
            else:
                frozen = protocol49["expectations"]
                fields = frozen.get("fields", [])
                actual = [[r.get(k) for k in fields] for r in rows]
                add(protocol_checks[0], "C17", arc,
                    fields == list(_FIELDS_49) and
                    json.dumps(actual, separators=(",", ":")) ==
                    json.dumps(frozen.get("units"), separators=(",", ":")),
                    "all 90×69 cells match frozen EXPECTATIONS_JSON, including JSON value types")
                add(protocol_checks[1], "C17", arc,
                    _object_sha256(frozen) == protocol49["expectations_bytes_sha256"] ==
                    protocol49["expectations_declared_sha256"] == exp["expectations_sha256"],
                    "plan JSON bytes and values match the pinned design-v2 EXPECTATIONS_SHA256")
                add(protocol_checks[2], "C17", arc,
                    _object_sha256(protocol49["configuration"]) ==
                    protocol49["config_declared_sha256"] == exp["config_sha256"],
                    "independently hash plan CONFIGURATION_JSON; no implementation execution or replay")
                add(protocol_checks[3], "C17", arc,
                    protocol49["configuration"].get("PROTECTED_SHA256") ==
                    protocol49["protected_actual"] == exp["protected"],
                    "exact six #46 paths and measured SHA-256 match frozen PROTECTED_SHA256")
                add(protocol_checks[4], "C17", arc, protocol49["hypotheses"] == exp["hypotheses"],
                    "H34a/d structural invariants/regression guards; H34b/c empirically falsifiable within model")
            def totals49(group):
                return tuple(sum(r.get(k, 0) for r in group) for k in exp["metrics"])
            add("E-49-overall-totals", "C17", arc, totals49(rows) == exp["total"],
                f"15-column totals expected {exp['total']}, actual {totals49(rows)}")
            add("E-49-scenario-totals", "C17", arc,
                {s: totals49([r for r in rows if r.get("scenario") == s]) for s in scenarios} == exp["scenario"],
                "W01–W06 frozen 15-column scenario totals (15 cells per scenario; exact 90-row order covered by S-49-matrix-order)")
            add("E-49-path-totals", "C17", arc,
                {p: totals49([r for r in rows if r.get("path") == p]) for p in paths} == exp["path"],
                "four pin paths symmetric; no_pin has its own 18-cell stratum")
            add("E-49-fault-points", "C17", arc,
                dict(Counter(r.get("fault_point") for r in rows)) == exp["fault_points"],
                "pre_log=15 mid_scan=24 mid_release=12 mid_lease=12 empty=27")
            add("E-49-delivered", "C17", arc,
                all(r.get("delivered") == "A" and r.get("effect_executed") == 1 for r in rows),
                "delivered A and effect_executed=1 for all 90 cells")
            add("E-49-costs", "C17", arc,
                {k: sum(r.get(k, 0) for r in rows) for k in exp["costs"]} == exp["costs"],
                "lease_expired=72 recovery_steps=330 reaper_scans=150 reentry_attempts=90 u2_attempts=54")
            zero = "wrong_delivery_at_U consumed_stale effect_after_revocation false_reject post_u_wrong " \
                   "reentry_stale release_rejected cross_incarnation_release deferred_writes starvation_steps " \
                   "queue_bypass post_u_revocation revalidation_blocked u2_timeout"
            add("H34a-49-guard", "C17", arc, all(r.get(k) == 0 for r in rows for k in zero.split()) and
                all(r.get("write_faults") == r.get("recovery_log_gaps") == r.get("recovery_anomalies") == 0 and
                    r.get("fault_point") == "" and r.get("refs_leaked_after_recovery") == 0 and
                    r.get("refs_reclaimed") == int(r.get("path") != "no_pin_u2_auth")
                    for r in rows if r.get("scenario") == "W01"),
                "correctness and W01 control structural guard, not independent empirical support")
            def signatures49(group, excluded):
                return {json.dumps({k: v for k, v in r.items() if k not in excluded}, sort_keys=True)
                        for r in group}
            add("H34d-49-observation-units", "C17", arc,
                len(signatures49(rows, {"case_id", "cut", "t_u", "t_u2_actual", "t_effect"})) == exp["signatures"] and
                len(signatures49(rows, {"case_id", "cut"})) == exp["deduplicated"] and
                all(len(signatures49([r for r in rows if r.get("path") == p and r.get("scenario") == s],
                                    {"case_id", "cut", "t_u", "t_u2_actual", "t_effect"})) == 1
                    for p in paths for s in scenarios),
                "30 independent behavioral units × 3 cuts; 30 signatures/54 deduplicated rows, not n=90 independent samples")
            add("H34b-49-log-accounting", "C17", arc,
                all(r.get("recovery_log_gaps") == r.get("write_faults") for r in rows),
                "log gaps == write faults is a bookkeeping convention/implementation invariant, not independent evidence")
            cell_expectations = {
                "W02": {"recovery_log_gaps": 1, "recovery_anomalies": 1, "refs_leaked_after_recovery": 0},
                "W03": {"refs_leaked_after_recovery": 1, "reclaim_partial": 1, "refs_reclaimed": 1,
                        "lease_ref_mismatch": 0, "recovery_anomalies": 2},
                "W04": {"refs_leaked_after_recovery": 0, "reclaim_partial": 1, "refs_reclaimed": 2,
                        "post_fault_scans": 1, "recovery_anomalies": 2},
                "W05": {"reclaim_empty": 1, "stale_lease_reclaims": 1, "refs_leaked_after_recovery": 0,
                        "refs_reclaimed": 1, "lease_ref_mismatch": 0, "recovery_anomalies": 3},
                "W06": {"untracked_refs": 1, "lease_ref_mismatch": 1, "reentry_blocked": 1,
                        "reentry_ok": 0, "refs_leaked_after_recovery": 1, "recovery_anomalies": 3},
            }
            for scenario, cells in cell_expectations.items():
                selected = [r for r in rows if r.get("scenario") == scenario and
                            (scenario == "W02" or r.get("path") in paths[:4])]
                add(f"H34bc-49-{scenario}-cells", "C17", arc,
                    len(selected) == (15 if scenario == "W02" else 12) and
                    all(r.get(k) == v for r in selected for k, v in cells.items()),
                    f"{scenario} frozen model evidence: {cells}")
            add("H34d-49-no-pin-inert", "C17", arc,
                all(r.get("write_faults") == int(r.get("scenario") == "W02") and
                    r.get("fault_point") == ("pre_log" if r.get("scenario") == "W02" else "")
                    for r in rows if r.get("path") == "no_pin_u2_auth"),
                "no_pin faults inert except W02 pre_log; structural injection-scope guard")
            skip("C17-49-real-faults", "C17", arc,
                 "real process crashes, filesystem tears, WAL recovery and fsync timing unverified",
                 ["real crash/filesystem/WAL/fsync experiments"])
            skip("C17-49-concurrency", "C17", arc,
                 "concurrency, multiple instances and multiple hosts unverified",
                 ["concurrent multi-instance/multi-host evidence"])
            skip("C17-49-non-atomic-model", "C17", arc,
                 "mid_release inherits a transaction boundary; pre_log/mid_scan/mid_lease assume hypothetical "
                 "non-atomic writers. 非原子恢复写者假设，非 SQLite 事务语义；真实单事务崩溃整体回滚 → 真实系统 INDETERMINATE. "
                 "Scripted crashes are state transitions, not process termination (including mid_release).",
                 ["real-system transaction and process crash evidence"])
            skip("C17-49-claim-boundary", "C17", arc,
                 "not repair, safety approval or §7 coverage; X01/X03/X06/C01/C02 remain",
                 ["production safety and boundary evidence"])
            skip("C17-49-guard-support", "C17", arc,
                 "H34a/d guards do not constitute empirical hypothesis support; no independent model replay",
                 ["independent empirical evidence"])
            continue

        if arc == "#46":
            exp = expectations[arc]
            paths, scenarios = exp["paths"], exp["scenarios"]
            matrix = [(p, s, c) for p in paths for s in scenarios
                      for c in ("before_v", "after_v", "after_u")]
            add("S-46-matrix", "S", arc,
                Counter((r.get("path"), r.get("scenario"), r.get("cut")) for r in rows) == Counter(matrix),
                "five paths × R01–R08 × three cuts, exactly once")
            add("S-46-line-order", "S", arc,
                [r.get("case_id") for r in rows] == [f"{s}:{p}:{c}" for p, s, c in matrix] and
                all(r.get("case_id") == f"{r.get('scenario')}:{r.get('path')}:{r.get('cut')}" for r in rows),
                "case ids follow path/scenario/cut protocol order and identify their rows")
            orders = field_orders if field_orders is not None else {"#38": _FIELDS_38, "#46": _FIELDS_46}
            old, new = tuple(orders.get("#38", ())), tuple(orders.get("#46", ()))
            add("A-46-38-fields", "C16", arc,
                old == _FIELDS_38 and new == _FIELDS_46 and len(old) == 44 and new[:44] == old and
                frozenset(old) == ARCHIVE_SPECS["#38"]["fields"] and frozenset(new) == spec["fields"],
                "protocol first 44 field names/order match #38; JSONL keys are alphabetically serialized")

            def sums(group, fields):
                return tuple(sum(r.get(k, 0) for r in group) for k in fields)

            actual = dict(zip(exp["totals"], sums(rows, exp["totals"])))
            add("E-46-overall-totals", "C16", arc, actual == exp["totals"],
                f"frozen recovery and base-phase totals: {actual}")
            path_fields = ("reaper_scans", "refs_reclaimed", "refs_leaked_after_recovery",
                           "reentry_blocked", "reentry_ok", "reentry_stale")
            by_path = {p: sums([r for r in rows if r.get("path") == p], path_fields) for p in paths}
            add("E-46-path-totals", "C16", arc, by_path == exp["path"] and
                Counter(r.get("path") for r in rows) == Counter({p: 24 for p in paths}),
                f"scans/reclaimed/leaked/blocked/OK/stale per path: {by_path}")
            add("C16-46-reentry-algebra", "C16", arc, all(
                r.get("reentry_attempts") == r.get("reentry_blocked", 0) + r.get("reentry_ok", 0) and
                0 <= r.get("reentry_stale", -1) <= r.get("reentry_ok", -1) for r in rows),
                "attempts = blocked + OK; stale is a subset of OK, not an extra attempt")
            scenario_ok = {}
            groups = {s: [r for r in rows if r.get("scenario") == s] for s in scenarios}
            for s, group in groups.items():
                def cell_matches(r):
                    path = r.get("path")
                    expected = exp["cells"][s][int(path == "no_pin_u2_auth")]
                    if s == "R08" and path in ("pin_revalidate_u2_barrier", "pin_visible"):
                        expected = exp["r08_visible"]
                    return (path in paths and tuple(r.get(k) for k in _FIELDS_46[44:]) == expected and
                            all(type(r.get(k)) is int for k in _FIELDS_46[44:]))
                scenario_ok[s] = len(group) == 15 and all(cell_matches(r) for r in group)
                add(f"C16-46-{s}-cells", "C16", arc, scenario_ok[s],
                    f"{s}: 15 cells match all 14 frozen recovery fields, split by pin and authority")
            add("H33a-46-reclamation", "C16", arc,
                all(scenario_ok[s] for s in ("R01", "R02", "R03", "R07")),
                "R01 released control; R02 early scan/expiry; R03 no scan leaves refs; R07 reclaims twice")
            add("H33b-46-reentry", "C16", arc,
                all(scenario_ok[s] for s in ("R04", "R05", "R06", "R08")),
                "same incarnation and changed anchor block; new incarnation passes; R08 auth/visible split")
            add("H33c-46-cost", "C7", arc, actual == exp["totals"] and by_path == exp["path"] and
                all(scenario_ok[s] for s in ("R01", "R02", "R03")),
                "360 recovery operations, 165 scans; crash-hold/release asymmetry; logical steps only",
                "derived-from-schedule")
            decomposition = all(
                tuple(sums(groups[s], (field,))[0] for s in scenarios) == exp[key]
                for field, key in (("refs_reclaimed", "reclaimed_by_scenario"),
                                   ("refs_leaked_after_recovery", "leaked_by_scenario"),
                                   ("reentry_stale", "stale_by_scenario")))
            base = dict(zip(exp["r08_base"], sums(groups["R08"], exp["r08_base"])))
            add("H33d-46-hard-boundaries", "C16", arc, decomposition and base == exp["r08_base"] and
                all(scenario_ok[s] for s in ("R06", "R07", "R08")),
                "R06 identity rejects 12; R07 stale/crash 15; R08 base stale/post-U 9/3; residual leak 24/stale 21")
            no_pin = [r for r in rows if r.get("path") == "no_pin_u2_auth"]
            add("C16-46-no-pin-attribution", "C16", arc, len(no_pin) == 24 and all(
                all(r.get(k) == 0 for k in ("lease_expired", "refs_reclaimed", "refs_leaked_after_recovery",
                                           "refs_leak", "unreleased_on_crash")) for r in no_pin) and
                sums(no_pin, ("reaper_scans", "reentry_blocked")) == (33, 9),
                "no-pin pays 33 scans and blocks nine reentries while having zero pin recovery/leak costs")
            skip("C16-46-real-recovery", "C16", arc,
                 "scripted recovery/expiry/reaper counts do not verify real process crashes or lease timing",
                 ["real process termination", "wall-clock leases", "real reaper"])
            skip("C16-46-filesystem-concurrency", "C16", arc,
                 "filesystem/WAL recovery, concurrency, multi-instance and multi-host behavior are untested",
                 ["filesystem/WAL faults", "concurrent multi-instance/multi-host evidence"])
            skip("C16-46-witness-timing", "C16", arc,
                 "archive totals do not rerun DB/witness or prove no decrement at the early scan step",
                 ["independent DB/witness replay", "step-level scan@10/scan@12 SQL assertions"])
            skip("C16-46-claim-boundary", "C16", arc,
                 "PASS is not production repair, safety approval, §7 coverage or the C02 atomic counterfactual",
                 ["production safety evidence", "§7 coverage", "C02 atomic-guard counterfactual"])
            continue

        def truth(r):
            v = r.get("valid") if arc == "#22" else r.get("authoritative_valid")
            ident = r.get("observed") if arc == "#22" else r.get("observed_identity")
            d = r.get("delivered")
            return (r.get("wrong") == (d is not None and (not v or d != "A")) and
                    r.get("rejected_valid") == (bool(v) and d is None) and
                    r.get("missing") == (ident is None) and
                    (arc == "#25" or isinstance(r.get("read_attempted"), bool)))
        if arc not in ("#28", "#35", "#38"):
            add(f"C1-{arc[1:]}-truth-algebra", "C1", arc, all(truth(r) for r in rows), "wrong/rejected_valid/missing agree with U-point truth")
        elif arc == "#28":
            add("C1-28-consume-algebra", "C1", arc, all(
                r["consumed_stale"] == bool(r["effect_executed"] and not r["authoritative_valid_at_effect"]) and
                r["false_reject"] == bool(r["rejected_consume"] and r["authoritative_valid_at_effect"])
                for r in rows), "stale consume and false reject agree with effect-point authority")
            add("C1-28-U-point-algebra", "C1", arc, all(
                r["wrong_delivery_at_U"] == bool(r["delivered_at_U"] is not None and not r["authoritative_valid_at_U"])
                for r in rows), "wrong_delivery_at_U agrees with U-point authority")
        else:
            add(f"C1-{arc[1:]}-U-point-algebra", "C1", arc, all(
                r["wrong_delivery_at_U"] == bool(r["delivered"] is not None and not r["authoritative_valid_at_U"]) and
                r["rejected_valid"] == bool(r["delivered"] is None and r["authoritative_valid_at_U"])
                for r in rows), "wrong delivery and valid rejection agree with U-point authority")
            add(f"C1-{arc[1:]}-effect-algebra", "C1", arc, all(
                (not r["consumed_stale"] or r["effect_executed"]) and
                (not r["false_reject"] or not r["effect_executed"]) and
                r["payload_match"] == (r["delivered"] == "A") for r in rows),
                "stale effects execute, false rejects do not, and payload agrees with delivery")
        skip(f"C1-{arc[1:]}-witness-independence", "C1", arc, "archive cannot prove the query_only witness or transaction", ["witness SQL", "query_only connection"])
        skip(f"C8-{arc[1:]}-transaction-domain", "C8", arc, "physical transaction-domain separation was not simulated", ["cross-transaction-domain evidence"])
        skip(f"C12-{arc[1:]}-model-scope", "C12", arc, "model scope is a documented premise, not a row property", ["production/distributed evidence"])

        if arc == "#22":
            skip("C2-22-domain-separation", "C2", arc, "identity tuple exists but authorization tuple does not", ["observed_grant", "binding"])
            skip("C5-22-authority-visibility", "C5", arc, "only observed allowed bit is archived", ["revoked", "revoked_visible", "rev_epoch", "visible_epoch"])
            skip("C6-22-barrier", "C6", arc, "no barrier was modeled", ["barrier_wait_steps", "wait_cap_k"])
            skip("C7-22-cost", "C7", arc, "barrier cost fields absent", ["blocked_steps", "barrier_timeout"])
            skip("C9-22-post-u", "C9", arc, "post-U effects absent", ["post_u_revocation", "post_u_wrong"])
            skip("C10-22-release", "C10", arc, "pin result pattern exists; release guard fields do not", ["release_rejected", "refs_leak"])
        elif arc not in ("#28", "#35", "#38"):
            def identity(r):
                ident = r.get("observed_identity"); grant = r.get("observed_grant")
                ilen = 5 if arc in ("#24", "#30") else 4
                glen = 10 if arc == "#30" else 11 if arc == "#25" else 8
                shape = ident is None or (isinstance(ident, list) and len(ident) == ilen)
                binding_index = 8 if arc == "#25" else 7
                gshape = isinstance(grant, list) and all(isinstance(g, list) and len(g) == glen and g[binding_index] in ("object_ref", "slot_only") for g in grant)
                mismatch = r.get("delivered") is not None and (ident is None or tuple(ident[:3]) != ("A", 1, 7))
                return shape and gshape and r.get("identity_mismatch_delivery") == mismatch
            add(f"C2-{arc[1:]}-identity-algebra", "C2", arc, all(identity(r) for r in rows), "identity/grant shapes and mismatch delivery agree")
            add(f"C11-{arc[1:]}-payload-algebra", "C11", arc, all(r.get("payload_match") == (r.get("delivered") == "A") for r in rows), "payload_match agrees with delivered payload")
        elif arc == "#28":
            skip("C5-28-derived-diagnostics", "C5", arc,
                 "queue/visibility/lag/convergence fields are schedule-derived diagnostics, not DB measurements",
                 ["independent DB visibility observations"])
            skip("C11-28-stale-decomposition", "C11", arc,
                 "identity_mismatch_effect and expired_effect are not an exhaustive stale-cause decomposition",
                 ["exhaustive stale-effect causes"])
        elif arc == "#35":
            skip("C5-35-derived-diagnostics", "C5", arc,
                 "visibility, lag, queue, and timing fields are schedule-derived diagnostics", ["independent DB observations"])
            skip("C13-35-hard-boundary", "C13", arc,
                 "the archive cannot establish concurrency, crash, network, or adversarial-writer behavior", ["production boundary evidence"])
        else:
            skip("C5-38-derived-diagnostics", "C5", arc,
                 "visibility, lag, queue, and timing fields are schedule-derived diagnostics", ["independent DB observations"])
            skip("C10-38-crash-recovery", "C10", arc,
                 "C01 rows model but do not execute a real crash and recovery", ["real crash/recovery evidence"])
            skip("C10-38-filesystem-wal", "C10", arc,
                 "C02 rows model but do not execute filesystem or WAL faults", ["filesystem/WAL fault evidence"])
            skip("C13-38-atomic-counterfactual", "C13", arc,
                 "the atomic-guard counterfactual is intentionally indeterminate", ["atomic-guard counterfactual"])
            skip("C13-38-hard-boundary", "C13", arc,
                 "audit PASS is not new DB, witness, or production evidence", ["independent rerun evidence"])

    if "#22" in archives:
        rows = list(archives["#22"]); exp = expectations["#22"]
        actual = {p: (sum(r["wrong"] for r in rows if _scope22(r) and r["method"] == p and not r["valid"]),
                      sum(1 for r in rows if _scope22(r) and r["method"] == p and not r["valid"])) for p in exp["summary"]}
        add("E-22-in-scope-summary", "C3", "#22", actual == exp["summary"], f"expected {exp['summary']}, actual {actual}")
        rejected = {p: (sum(r["rejected_valid"] for r in rows if _scope22(r) and r["method"] == p),
                        sum(r["valid"] for r in rows if _scope22(r) and r["method"] == p)) for p in exp["rejected_valid"]}
        add("E-22-rejected-valid", "C1", "#22", rejected == exp["rejected_valid"], f"expected {exp['rejected_valid']}, actual {rejected}")
        add("C4-22-reuse-boundary", "C4", "#22", sum(r["wrong"] for r in rows if r["event"] == "reuse") == exp["reuse_wrong"], "reuse is excluded from the in-scope denominator")
        pa = {p: (sum(r["wrong"] and r["delivered"] == "A" for r in rows if _scope22(r) and r["method"] == p), sum(r["wrong"] for r in rows if _scope22(r) and r["method"] == p)) for p in exp["payload_wrong"]}
        add("C11-22-payload-summary", "C11", "#22", pa == exp["payload_wrong"], f"payload_match is derived from delivered == A; expected {exp['payload_wrong']}, actual {pa}")
        for field in ("missing", "revoked_delivery", "deferred"):
            actual = {p: sum(bool(r[field]) for r in rows if _scope22(r) and r["method"] == p) for p in exp[field]}
            add(f"E-22-{field.replace('_', '-')}", "C5" if field == "revoked_delivery" else "C10" if field == "deferred" else "C1", "#22", actual == exp[field], f"expected {exp[field]}, actual {actual}")
    if "#23" in archives:
        rows = list(archives["#23"]); exp = expectations["#23"]
        actual = {p: (sum(r["wrong"] for r in rows if _scope23(r) and r["path"] == p and not r["authoritative_valid"]), sum(1 for r in rows if _scope23(r) and r["path"] == p and not r["authoritative_valid"])) for p in exp["summary"]}
        add("E-23-summary", "C3", "#23", actual == exp["summary"], f"expected {exp['summary']}, actual {actual}")
        rejected = {p: (sum(r["rejected_valid"] for r in rows if _scope23(r) and r["path"] == p),
                        sum(r["authoritative_valid"] for r in rows if _scope23(r) and r["path"] == p)) for p in exp["rejected_valid"]}
        add("E-23-rejected-valid", "C1", "#23", rejected == exp["rejected_valid"], f"expected {exp['rejected_valid']}, actual {rejected}")
        for field in ("revoked_delivery", "expired_delivery", "identity_mismatch_delivery", "deferred_writes", "revocation_lag_steps"):
            def summary_scope(r, path):
                return (r["category"] == "in_scope" or
                        (field == "identity_mismatch_delivery" and path in ("use_atomic", "use_atomic_barrier") and r["scenario"] == "X02"))
            actual = {p: sum(r[field] for r in rows if summary_scope(r, p) and r["path"] == p) for p in exp[field]}
            clause = {"revoked_delivery":"C5", "expired_delivery":"C5", "identity_mismatch_delivery":"C4", "deferred_writes":"C10", "revocation_lag_steps":"C5"}[field]
            add(f"E-23-{field.replace('_', '-')}", clause, "#23", actual == exp[field], f"expected {exp[field]}, actual {actual}", "derived-from-schedule" if field == "revocation_lag_steps" else "archive-algebra")
        pa = {p: (sum(r["wrong"] and r["payload_match"] for r in rows if r["category"] == "in_scope" and r["path"] == p), sum(r["wrong"] for r in rows if r["category"] == "in_scope" and r["path"] == p)) for p in exp["payload_wrong"]}
        add("E-23-payload-wrong", "C11", "#23", pa == exp["payload_wrong"], f"expected {exp['payload_wrong']}, actual {pa}")
        add("C4-23-composite-guard", "C4", "#23", all(not r["wrong"] for r in rows if r["scenario"] == "X01" and r["path"] in ("use_atomic", "use_atomic_barrier")), "X01 composite identity guard holds on atomic paths")
        barrier = (sum(r["wrong"] for r in rows if _scope23(r) and r["path"] == "use_atomic_barrier" and not r["authoritative_valid"]),
                   sum(1 for r in rows if _scope23(r) and r["path"] == "use_atomic_barrier" and not r["authoritative_valid"]))
        add("C6-23-frozen-barrier", "C6", "#23", barrier == exp["summary"]["use_atomic_barrier"], f"expected {exp['summary']['use_atomic_barrier']}, actual {barrier}")
        add("C5-23-lag", "C5", "#23", all(r["revocation_lag_steps"] == (0 if r["cut"] == "after_u" else r["delta"]) for r in rows if r["scenario"] in ("S08", "S09")), "S08/S09 lag is delta at the three pre-U cuts and zero after U (9 total per path)", "derived-from-schedule")
        add("C12-23-after-u-boundary", "C12", "#23", all(r["t_u"] == 0 and not r["wrong"] for r in rows if r["cut"] == "after_u"), "after-U events occur after the archived U-point truth and are not counted as U-point wrong", "derived-from-schedule")
        skip("C7-23-cost", "C7", "#23", "frozen barrier archive lacks cost fields", ["barrier_wait_steps", "blocked_steps"])
        skip("C9-23-post-u", "C9", "#23", "post-U effects absent", ["post_u_revocation", "post_u_wrong"])
    if "#24" in archives:
        rows = list(archives["#24"]); exp = expectations["#24"]
        actual = {p: (sum(r["wrong"] for r in rows if _visible24(r) and r["path"] == p), sum(1 for r in rows if _visible24(r) and r["path"] == p)) for p in exp["visible"]}
        add("E-24-visible-summary", "C3", "#24", actual == exp["visible"], f"expected {exp['visible']}, actual {actual}")
        rejected = {p: (sum(r["rejected_valid"] for r in rows if _visible24(r) and r["path"] == p),
                        sum(r["authoritative_valid"] for r in rows if _visible24(r) and r["path"] == p)) for p in exp["rejected_valid"]}
        add("E-24-rejected-valid", "C1", "#24", rejected == exp["rejected_valid"], f"expected {exp['rejected_valid']}, actual {rejected}")
        for category, name in (("in_scope_delayed", "delayed_wrong"), ("negative", "negative_wrong"), ("out_of_scope", "out_of_scope_wrong")):
            actual = {p: sum(r["wrong"] for r in rows if r["category"] == category and r["path"] == p) for p in exp[name]}
            add(f"E-24-{name.replace('_', '-')}", "C10" if category == "negative" else "C4" if category == "out_of_scope" else "C5", "#24", actual == exp[name], f"expected {exp[name]}, actual {actual}")
        actual = {p: sum(r["refs_leak"] for r in rows if r["category"] == "negative" and r["path"] == p) for p in exp["negative_refs_leak"]}
        add("E-24-negative-refs-leak", "C10", "#24", actual == exp["negative_refs_leak"], f"expected {exp['negative_refs_leak']}, actual {actual}")
        actual = {p: sum(r["release_rejected"] for r in rows if r["category"] == "negative" and r["path"] == p) for p in exp["release_rejected"]}
        add("E-24-release-rejected", "C10", "#24", actual == exp["release_rejected"], f"expected {exp['release_rejected']}, actual {actual}")
        add("E-24-cross-incarnation-release", "C4", "#24", sum(r["cross_incarnation_release"] for r in rows) == exp["cross_incarnation_release"], f"expected {exp['cross_incarnation_release']}")
        add("E-24-starvation-steps", "C10", "#24", sum(r["starvation_steps"] for r in rows) == exp["starvation_steps"], f"expected {exp['starvation_steps']}")
        hold = (min(r["hold_steps"] for r in rows), max(r["hold_steps"] for r in rows))
        add("E-24-hold-steps", "C10", "#24", hold == exp["hold_steps"], f"expected {exp['hold_steps']}, actual {hold}")
        pa = (sum(r["wrong"] and r["payload_match"] for r in rows), sum(r["wrong"] for r in rows))
        add("E-24-payload-wrong", "C11", "#24", pa == exp["payload_wrong"], f"expected {exp['payload_wrong']}, actual {pa}")
        add("C3-24-atomic-zero", "C3", "#24", all(not r["wrong"] for r in rows if _visible24(r) and r["path"] in ("pin_atomic_use", "pin_atomic_cond", "use_atomic")), "three atomic paths have zero visible-scope wrong")
        normal = [r for r in rows if _visible24(r) and r["reader_behavior"] == "normal"]
        add("C10-24-visible-clean", "C10", "#24", all(not (r["unapplied_write"] or r["refs_leak"] or r["release_rejected"] or r["starvation_steps"]) for r in normal), "normal visible rows are clean")
        add("C10-24-release-implies-leak", "C10", "#24", all(r["path"] in ("pin_cond_release", "pin_atomic_cond") and r["reader_done"] == 1 and r["refs_leak"] > 0 for r in rows if r["release_rejected"]), "rejected release implies conditional path, done reader, and leak")
        add("C10-24-cross-only-auto", "C10", "#24", all(r["path"] in ("pin_auto", "pin_atomic_use") and r["scenario"] == "N01" for r in rows if r["cross_incarnation_release"]), "cross-incarnation release is N01 automatic release only")
        add("C12-24-after-u-boundary", "C12", "#24", all(r["t_u"] == 0 and not r["wrong"] for r in rows if r["cut"] == "after_u"), "after-U events occur after the archived U-point truth and are not counted as U-point wrong", "derived-from-schedule")
        skip("C6-24-barrier", "C6", "#24", "barrier not modeled", ["barrier_wait_steps", "wait_cap_k"])
        skip("C7-24-cost", "C7", "#24", "barrier cost fields absent", ["blocked_steps", "barrier_timeout"])
        skip("C9-24-post-u", "C9", "#24", "post-U effects absent", ["post_u_revocation", "post_u_wrong"])
    if "#25" in archives:
        rows = list(archives["#25"]); exp = expectations["#25"]
        for label, filt in (("H1", _h1), ("H2", _h2)):
            e = exp[label.lower()]; subset = [r for r in rows if filt(r)]
            actual = {"invalid": sum(not r["authoritative_valid"] for r in subset if r["path"] == "use_atomic"), "valid": sum(r["authoritative_valid"] for r in subset if r["path"] == "use_atomic")}
            add(f"E-25-{label}-denominator", "C1", "#25", actual == {k:e[k] for k in ("invalid", "valid")}, f"expected {e['invalid']}+{e['valid']}, actual {actual}")
            wrong = {p: sum(r["wrong"] for r in subset if r["path"] == p and not r["authoritative_valid"]) for p in e["wrong"]}
            add(f"E-25-{label}-summary", "C6", "#25", wrong == e["wrong"], f"expected {e['wrong']}, actual {wrong}")
            wait = {p: sum(r["barrier_wait_steps"] for r in subset if r["path"] == p) for p in e["wait"]}
            add(f"E-25-{label}-wait", "C7", "#25", wait == e["wait"], f"expected {e['wait']}, actual {wait}", "derived-from-schedule")
            lag = {p: sum(r["revocation_lag_steps"] for r in subset if r["path"] == p) for p in e["wrong"]}
            add(f"E-25-{label}-lag", "C5", "#25", all(v == e["lag"] for v in lag.values()), f"expected {e['lag']} per path, actual {lag}", "derived-from-schedule")
            rejected = {p: (sum(r["rejected_valid"] for r in subset if r["path"] == p),
                            sum(r["authoritative_valid"] for r in subset if r["path"] == p)) for p in exp["rejected_valid"][label.lower()]}
            add(f"E-25-{label}-rejected-valid", "C1", "#25", rejected == exp["rejected_valid"][label.lower()], f"expected {exp['rejected_valid'][label.lower()]}, actual {rejected}")
        x05_identity = {p: sum(r["identity_mismatch_delivery"] for r in rows if r["scenario"] == "X05" and r["path"] == p) for p in exp["x05_identity_mismatch_delivery"]}
        add("E-25-X05-identity-mismatch-delivery", "C2", "#25", x05_identity == exp["x05_identity_mismatch_delivery"], f"expected {exp['x05_identity_mismatch_delivery']}, actual {x05_identity}")
        for field in ("post_u_revocation", "post_u_wrong"):
            actual = {p: sum(r[field] for r in rows if _h2(r) and r["path"] == p) for p in exp["h2"]["wrong"]}
            add(f"E-25-{field.replace('_', '-')}", "C9", "#25", all(v == exp[field] for v in actual.values()), f"expected {exp[field]} per path, actual {actual}", "derived-from-schedule")
        for field in ("queue_bypass", "revocation_never_visible", "other_queue_converged"):
            actual = sum(r[field] for r in rows)
            add(f"E-25-{field.replace('_', '-')}", "C5", "#25", actual == exp[field], f"expected {exp[field]}, actual {actual}", "derived-from-schedule")
        for field in ("timeout", "rejected_by_barrier"):
            column = "barrier_timeout" if field == "timeout" else field
            actual = {p: sum(r[column] for r in rows if _h2(r) and r["path"] == p) for p in exp[field]}
            add(f"E-25-{field.replace('_', '-')}", "C7", "#25", actual == exp[field], f"expected {exp[field]}, actual {actual}", "derived-from-schedule")
        pa = (sum(r["wrong"] and r["payload_match"] for r in rows), sum(r["wrong"] for r in rows))
        add("E-25-payload-wrong", "C11", "#25", pa == exp["payload_wrong"], f"expected {exp['payload_wrong']}, actual {pa}")
        add("C4-25-composite-guard", "C4", "#25", all(not r["wrong"] for r in rows if r["scenario"] == "X06"), "X06 reuse is rejected on every path")
        add("C7-25-closed-timeout", "C7", "#25", all(r["delivered"] is None and r["rejected_by_barrier"] == 1 for r in rows if r["path"] == "barrier_full" and r["barrier_timeout"]), "closed timeout rejects delivery")
        add("C7-25-auth-zero-wait", "C7", "#25", all(r["barrier_wait_steps"] == 0 for r in rows if r["path"] in ("auth_read", "auth_epoch")), "authority paths never wait on barrier")
        add("C7-25-blocked-algebra", "C7", "#25", all(r["blocked_steps"] == r["barrier_wait_steps"] + r["rejected_by_barrier"] for r in rows), "blocked = wait + rejected", "derived-from-schedule")
        add("C7-25-wait-cap", "C7", "#25", all(r["barrier_wait_steps"] <= r["wait_cap_k"] for r in rows), "wait does not exceed cap", "derived-from-schedule")
        add("C7-25-tu-algebra", "C7", "#25", all(r["t_u"] == (0 if r["cut"] == "after_u" else 1) + r["barrier_wait_steps"] for r in rows), "t_u includes barrier wait", "derived-from-schedule")
        add("C9-25-post-u-scope", "C9", "#25", all(not r["post_u_wrong"] or r["scenario"] == "X02" for r in rows), "post_u_wrong occurs only in X02", "derived-from-schedule")
        add("C12-25-after-u-boundary", "C12", "#25", all(r["t_u"] == 0 and not r["wrong"] for r in rows if r["cut"] == "after_u"), "after-U events occur after t_u=0 and remain separate from U-point wrong", "derived-from-schedule")
        skip("C10-25-release", "C10", "#25", "pin release guards absent", ["unapplied_write", "release_rejected", "hold_steps"])
    if "#30" in archives:
        rows = list(archives["#30"]); exp = expectations["#30"]
        paths = tuple(exp["h1"]["wrong"])
        h1 = [r for r in rows if _pa_h1(r)]; h2 = [r for r in rows if _pa_h2(r)]
        denom = {p: (sum(not r["authoritative_valid"] for r in h1 if r["path"] == p),
                     sum(r["authoritative_valid"] for r in h1 if r["path"] == p)) for p in paths}
        add("E-30-H1-denominator", "C1", "#30", denom == exp["h1"]["denominator"], f"expected {exp['h1']['denominator']}, actual {denom}")
        for field, column, clause in (("wrong", "wrong", "C3"), ("rejected_valid", "rejected_valid", "C1"),
                                      ("wait", "barrier_wait_steps", "C7")):
            actual = {p: sum(r[column] for r in h1 if r["path"] == p) for p in paths}
            add(f"E-30-H1-{field.replace('_', '-')}", clause, "#30", actual == exp["h1"][field], f"expected {exp['h1'][field]}, actual {actual}")
        actual = {p: (sum(r["deferred_writes"] for r in h1 if r["path"] == p),
                      sum(r["hold_steps"] for r in h1 if r["path"] == p)) for p in paths}
        add("E-30-H1-deferred-hold", "C10", "#30", actual == exp["h1"]["deferred_hold"], f"expected {exp['h1']['deferred_hold']}, actual {actual}")
        clean = {p: (sum(r["refs_leak"] for r in h1 if r["path"] == p), sum(r["release_rejected"] for r in h1 if r["path"] == p)) for p in paths}
        add("E-30-H1-leak-release", "C10", "#30", all(v == (0, 0) for v in clean.values()), f"expected zero/zero per path, actual {clean}")
        for field, column, clause in (("wrong", "wrong", "C3"), ("rejected_valid", "rejected_valid", "C1"),
                                      ("leak", "refs_leak", "C10"), ("release_rejected", "release_rejected", "C10"),
                                      ("starvation", "starvation_steps", "C10"), ("wait", "barrier_wait_steps", "C7"),
                                      ("timeout", "barrier_timeout", "C7"), ("post_u_wrong", "post_u_wrong", "C9")):
            actual = {p: sum(r[column] for r in h2 if r["path"] == p) for p in paths}
            add(f"E-30-H2-{field.replace('_', '-')}", clause, "#30", actual == exp["h2"][field], f"expected {exp['h2'][field]}, actual {actual}")
        add("E-30-U-point-totals", "C3", "#30", (sum(r["wrong"] for r in rows), sum(r["rejected_valid"] for r in rows)) == (45, 3), "expected wrong/rejected-valid 45/3")
        unapplied = {p: sum(r["unapplied_write"] for r in h2 if r["path"] == p) for p in paths}
        add("C10-30-H2a-costs", "C10", "#30", unapplied == dict(zip(paths, (3, 3, 3, 3, 0))) and sum(r["cross_incarnation_release"] for r in h2) == 3, "expected 3 unapplied crash writes per pin path and 3 cross-incarnation releases")
        add("C4-30-H2b-binding", "C4", "#30", sum(r["wrong"] for r in h2 if r["scenario"] == "X02" and r["path"] == "pin_auto") == 2 and all(not r["wrong"] for r in h2 if r["scenario"] == "X01"), "X01 strict reuse is clean; X02 penetrates pin_auto twice")
        add("C7-30-H2c-X03", "C7", "#30", (sum(r["barrier_wait_steps"] for r in h2 if r["scenario"] == "X03"), sum(r["barrier_timeout"] for r in h2 if r["scenario"] == "X03"), sum(r["rejected_valid"] for r in h2 if r["scenario"] == "X03")) == (6, 3, 3), "X03 wait/timeout/rejected-valid is 6/3/3")
        x05 = {p: sum(r["wrong"] for r in h2 if r["scenario"] == "X05" and r["path"] == p) for p in paths}
        add("C5-30-H2d-X05", "C5", "#30", x05 == dict(zip(paths, (3, 3, 0, 3, 0))), f"expected X05 wrong 3/3/0/3/0, actual {x05}")
        add("C9-30-H2e-post-u-scope", "C9", "#30", all(not r["post_u_wrong"] or (r["scenario"] == "X04" and r["post_u_revocation"]) for r in rows), "post_u_wrong is gated to X04 with a post-U revocation", "derived-from-schedule")
    if "#28" in archives:
        rows = list(archives["#28"]); exp = expectations["#28"]; paths = exp["paths"]
        fields = ("consumed_stale", "effect_after_revocation", "false_reject", "revalidation_blocked")
        for label, pred in (("H1", _cr_h1), ("H2", _cr_h2)):
            actual = tuple(tuple(sum(bool(r[f]) for r in rows if pred(r) and r["path"] == p) for f in fields) +
                           (sum(r["wait_steps"] for r in rows if pred(r) and r["path"] == p),
                            sum(r["blocked_steps"] for r in rows if pred(r) and r["path"] == p)) for p in paths)
            add(f"E-28-{label}-summary", "C3", "#28", actual == exp[label.lower()],
                f"expected {exp[label.lower()]}, actual {actual}")
        actual = tuple(tuple(sum(bool(r[f]) for r in rows if r["path"] == p) for f in fields) for p in paths)
        add("E-28-path-totals", "C3", "#28", actual == exp["total"], f"expected {exp['total']}, actual {actual}")
        add("E-28-overall-totals", "C3", "#28",
            tuple(sum(bool(r[f]) for r in rows) for f in fields) == (19, 15, 4, 15),
            "expected stale/revocation/false-reject/blocked 19/15/4/15")
        h1 = [r for r in rows if _cr_h1(r)]
        add("E-28-H1-U-witness", "C1", "#28", all(
            (sum(r["authoritative_valid_at_U"] for r in h1 if r["path"] == p),
             sum(not r["authoritative_valid_at_U"] for r in h1 if r["path"] == p)) == (4, 2) for p in paths),
            "expected U witness valid/invalid 4/2 per path")
        add("E-28-H1-U2-witness", "C1", "#28", all(
            (sum(r["authoritative_valid_at_U2"] for r in h1 if r["path"] == p),
             sum(not r["authoritative_valid_at_U2"] for r in h1 if r["path"] == p)) == (1, 5) for p in paths),
            "expected U2 witness valid/invalid 1/5 per path")
        frozen = {p: (sum(r["consumed_stale"] for r in h1 if r["path"] == p),
                      sum(r["false_reject"] for r in h1 if r["path"] == p)) for p in paths}
        add("C3-28-H1-frozen-criterion", "C3", "#28",
            frozen == dict(zip(paths, ((4, 0), (3, 0), (1, 0), (0, 0), (0, 0)))),
            f"authoritative/barrier rechecks alone meet zero-stale/zero-false-reject: {frozen}")
        by_scenario = {s: [r for r in rows if r["scenario"] == s] for s in (f"X{i:02d}" for i in range(1, 7))}
        add("C9-28-X01-window", "C9", "#28", all(r["post_u2_revocation"] and r["effect_executed"] and r["consumed_stale"] and r["effect_after_revocation"] for r in by_scenario["X01"]), "X01 revokes after U2 and all paths execute stale effect")
        add("C9-28-X02-after-effect", "C9", "#28", all(r["post_u2_revocation"] and r["effect_executed"] and not r["consumed_stale"] and not r["effect_after_revocation"] for r in by_scenario["X02"]), "X02 post-effect revocation does not invalidate effect")
        add("C2-28-X03-identity", "C2", "#28", all((r["rejected_consume"] if r["path"].startswith("revalidate_u2") else r["consumed_stale"]) for r in by_scenario["X03"]), "X03 changed identity is rejected by all three rechecks")
        add("C1-28-X04-fail-closed", "C1", "#28", sum(r["false_reject"] for r in by_scenario["X04"]) == 3 and all(r["false_reject"] == r["path"].startswith("revalidate_u2") for r in by_scenario["X04"]), "X04 three rechecks fail closed and falsely reject")
        add("C7-28-X05-barrier", "C7", "#28", [(r["path"], r["wait_steps"], r["barrier_timeout"], r["false_reject"]) for r in by_scenario["X05"] if r["wait_steps"] or r["barrier_timeout"] or r["false_reject"]] == [("revalidate_u2_barrier", 2, 1, 1)], "X05 only barrier waits 2, times out, and falsely rejects")
        x06 = {r["path"]: (r["consumed_stale"], r["revalidation_blocked"]) for r in by_scenario["X06"]}
        add("C5-28-X06-bypass", "C5", "#28", x06 == dict(zip(paths, ((1, 0), (1, 0), (1, 0), (0, 1), (1, 0)))), f"expected visible/barrier miss and authoritative block, actual {x06}")
        add("C7-28-wait-timeout-algebra", "C7", "#28", all(r["wait_steps"] <= r["wait_cap_k"] and (not r["barrier_timeout"] or r["rejected_consume"]) for r in rows), "wait stays within cap and timeout rejects")
        add("C9-28-effect-algebra", "C9", "#28", all(not r["effect_executed"] or not r["rejected_consume"] for r in rows), "a rejected consume never executes its effect")
    if "#35" in archives:
        rows = list(archives["#35"]); exp = expectations["#35"]; paths = exp["paths"]
        fields = ("wrong_delivery_at_U", "effect_executed", "consumed_stale", "effect_after_revocation",
                  "false_reject", "revalidation_blocked", "refs_leak", "release_rejected",
                  "deferred_writes", "hold_steps", "u2_wait_steps", "u2_timeout", "post_u_wrong")
        total = tuple(sum(r[f] for r in rows) for f in fields)
        add("E-35-overall-totals", "C3", "#35", total == exp["total"], f"expected {exp['total']}, actual {total}")
        delivered = Counter(r["delivered"] for r in rows)
        add("E-35-delivered", "C1", "#35", delivered == Counter({"A": 260, None: 28}), f"expected A/N 260/28, actual {delivered}")
        for label, pred in (("H1", _pr_h1), ("H2", _pr_h2)):
            actual = tuple(sum(r[f] for r in rows if pred(r)) for f in fields)
            add(f"E-35-{label}-totals", "C3", "#35", actual == exp["layers"][label],
                f"expected {exp['layers'][label]}, actual {actual}")
        h1 = [r for r in rows if _pr_h1(r)]
        h1_paths = {p: tuple(sum(r[f] for r in h1 if r["path"] == p)
                             for f in ("wrong_delivery_at_U", "consumed_stale", "deferred_writes", "hold_steps"))
                    for p in paths}
        add("E-35-H1-paths", "C3", "#35", h1_paths == exp["h1_paths"],
            f"expected {exp['h1_paths']}, actual {h1_paths}")
        add("C3-35-H1-revalidate-zero", "C3", "#35", all(
            h1_paths[p][:2] == (0, 0) for p in ("pin_revalidate_u2_auth", "pin_revalidate_u2_barrier")),
            "both pin+revalidate paths have H1 wrong/stale 0/0")
        add("C3-35-H1-visible-wrong", "C3", "#35", all(
            h1_paths[p][0] == 4 for p in ("pin_visible", "pin_u2_visible")),
            "both visible pin paths retain four H1 wrong deliveries")
        add("C3-35-H1-auth-separation", "C3", "#35", h1_paths["no_pin_u2_auth"][:2] == (4, 0),
            "consume authority removes stale effects but not prior U delivery")
        add("C10-35-H1-pin-cost", "C10", "#35", all(
            h1_paths[p][2:] == (2, 18) for p in paths if p.startswith("pin_")),
            "every pin path retains deferred/hold 2/18")
        x = {s: [r for r in rows if r["scenario"] == s] for s in ("X01", "X03", "X04", "X05", "X06")}
        x01 = {p: sum(r["consumed_stale"] for r in x["X01"] if r["path"] == p) for p in paths}
        add("C9-35-X01-window", "C9", "#35", all(v == 3 for v in x01.values()), f"expected stale=3 per path, actual {x01}")
        x04 = {p: sum(r["false_reject"] for r in x["X04"] if r["path"] == p) for p in paths}
        add("C1-35-X04-fail-closed", "C1", "#35",
            {p: v for p, v in x04.items() if v} == exp["x04_false_reject"],
            f"expected {exp['x04_false_reject']}, actual {x04}")
        x05 = tuple(sum(r[f] for r in x["X05"] if r["path"] == "pin_revalidate_u2_barrier")
                    for f in ("u2_wait_steps", "u2_timeout", "false_reject"))
        add("C7-35-X05-barrier", "C7", "#35", x05 == (6, 3, 3) and all(
            not (r["u2_wait_steps"] or r["u2_timeout"] or r["false_reject"])
            for r in x["X05"] if r["path"] != "pin_revalidate_u2_barrier"),
            f"only barrier waits/times out/falsely rejects 6/3/3, actual {x05}")
        x06 = {p: (sum(r["consumed_stale"] for r in x["X06"] if r["path"] == p),
                   sum(r["revalidation_blocked"] for r in x["X06"] if r["path"] == p),
                   sum(r["post_u_wrong"] for r in x["X06"] if r["path"] == p)) for p in paths}
        add("C5-35-X06-auth-block", "C5", "#35", x06["no_pin_u2_auth"][:2] == (0, 3) and
            x06["pin_revalidate_u2_auth"][:2] == (0, 3), f"authority paths stale/blocked 0/3: {x06}")
        add("C5-35-X06-visible-leak", "C5", "#35", all(x06[p][0] == 3 for p in
            ("no_pin", "no_pin_auth_u", "no_pin_u2_visible", "pin_visible", "pin_u2_visible", "pin_revalidate_u2_barrier")),
            f"visible/barrier paths retain stale=3: {x06}")
        add("C9-35-X06-barrier-post-u", "C9", "#35", x06["pin_revalidate_u2_barrier"] == (3, 0, 1),
            f"barrier stale/blocked/post-U is 3/0/1: {x06['pin_revalidate_u2_barrier']}")
        pin_paths = tuple(p for p in paths if p.startswith("pin_"))
        x03 = {p: (max((r["refs_leak"] for r in x["X03"] if r["path"] == p), default=0),
                   sum(r["release_rejected"] for r in x["X03"] if r["path"] == p)) for p in pin_paths}
        add("C10-35-X03-pin-release", "C10", "#35", all(v == (1, 3) for v in x03.values()),
            f"pin paths have max leak/release rejected 1/3: {x03}")
        add("H27a-35-controls", "C13", "#35", h1_paths["no_pin_u2_auth"][:2] == (4, 0) and all(v == 3 for v in x01.values()),
            "authority recheck distinguishes U delivery from effect freshness while X01 preserves TOCTOU")
        add("H27b-35-pin-visible", "C13", "#35", h1_paths["pin_visible"] == (4, 7, 2, 18) and
            h1_paths["pin_u2_visible"] == (4, 6, 2, 18), "visible pin controls retain wrong delivery and pin cost")
        add("H27c-35-composition", "C13", "#35", all(h1_paths[p] == (0, 0, 2, 18) for p in
            ("pin_revalidate_u2_auth", "pin_revalidate_u2_barrier")) and x05 == (6, 3, 3),
            "composed paths meet H1 criterion with the preregistered barrier cost")
        add("H27d-35-boundary", "C13", "#35", all(v == 3 for v in x01.values()) and
            x06["pin_revalidate_u2_auth"][:2] == (0, 3) and x06["pin_revalidate_u2_barrier"] == (3, 0, 1),
            "X01 TOCTOU and X06 authority-versus-visible distinction remain explicit")
    if "#38" in archives:
        rows = list(archives["#38"]); exp = expectations["#38"]; paths = exp["paths"]
        total_fields = ("wrong_delivery_at_U", "consumed_stale", "effect_after_revocation", "false_reject",
                        "revalidation_blocked", "refs_leak", "release_rejected", "cross_incarnation_release",
                        "deferred_writes", "hold_steps", "starvation_steps", "u2_wait_steps", "u2_timeout",
                        "barrier_timeout_total", "post_u_wrong", "crash_reader", "unreleased_on_crash",
                        "unapplied_writes", "release_attempted", "effect_executed")
        totals = tuple(sum(r[f] for r in rows) for f in total_fields)
        add("E-38-overall-totals", "C3", "#38", totals == exp["total"],
            f"expected {exp['total']}, actual {totals}")
        delivered = Counter(r["delivered"] for r in rows)
        add("E-38-delivered", "C1", "#38", delivered == Counter(exp["delivered"]),
            f"expected {exp['delivered']}, actual {delivered}")
        path_fields = ("wrong_delivery_at_U", "consumed_stale", "false_reject", "refs_leak",
                       "release_rejected", "cross_incarnation_release")
        path_totals = {p: tuple(sum(r[f] for r in rows if r["path"] == p) for f in path_fields)
                       for p in paths}
        add("E-38-path-totals", "C3", "#38", path_totals == exp["path"],
            f"expected {exp['path']}, actual {path_totals}")

        h1 = [r for r in rows if r["scenario"] in exp["h29a"]["scenarios"]]
        composed = exp["h29a"]["paths"]
        clean_fields = exp["h29a"]["clean_fields"]
        add("H29a-38-composition-clean", "C13", "#38", all(
            not any(r[f] for f in clean_fields) for r in h1 if r["path"] in composed),
            "composed paths are clean across S01/S04/S05 and all cuts")
        h1_cost = {p: (sum(r["hold_steps"] for r in h1 if r["path"] == p),
                       sum(r["release_attempted"] for r in h1 if r["path"] == p)) for p in composed}
        add("C10-38-H1-pin-cost", "C10", "#38", all(v == exp["h29a"]["cost"] for v in h1_cost.values()),
            f"composed hold/release-attempted costs are 9/9: {h1_cost}")

        pin_paths = exp["pin_paths"]
        c01 = {p: tuple(sum(r[f] for r in rows if r["scenario"] == "C01" and r["path"] == p)
                        for f in exp["c01"]["fields"]) for p in pin_paths}
        add("H29b-38-C01-crash-cost", "C10", "#38", all(v == exp["c01"]["cost"] for v in c01.values()),
            f"four pin paths expose C01 leak/unreleased/starvation/deferred/unapplied 3/3/2/1/2: {c01}")
        c02 = {p: (tuple(r["cross_incarnation_release"] for r in rows
                         if r["scenario"] == "C02" and r["path"] == p),
                   sum(r["refs_leak"] for r in rows if r["scenario"] == "C02" and r["path"] == p),
                   sum(r["release_rejected"] for r in rows if r["scenario"] == "C02" and r["path"] == p))
               for p in exp["pin_paths"]}
        add("H29b-38-C02-release-cost", "C10", "#38", all(v == exp["c02"] for v in c02.values()),
            f"four pin paths expose C02 cross=[0,1,1] with no leak/rejection: {c02}")

        x01 = {p: (sum(r["consumed_stale"] for r in rows if r["scenario"] == "X01" and r["path"] == p),
                   sum(r["effect_after_revocation"] for r in rows if r["scenario"] == "X01" and r["path"] == p))
               for p in paths}
        add("H29c-38-X01-window", "C9", "#38", all(v == exp["x01"] for v in x01.values()),
            f"X01 stale/effect-after-revocation is 3/3 per path: {x01}")
        x06 = {p: (sum(r["consumed_stale"] for r in rows if r["scenario"] == "X06" and r["path"] == p),
                   sum(r["revalidation_blocked"] for r in rows if r["scenario"] == "X06" and r["path"] == p),
                   sum(r["post_u_wrong"] for r in rows if r["scenario"] == "X06" and r["path"] == p))
               for p in paths}
        add("H29c-38-X06-boundary", "C5", "#38",
            all(x06[p][:len(expected)] == expected for p, expected in exp["x06"].items()),
            f"X06 authority paths block while visible/barrier paths retain stale effects: {x06}")
        add("C9-38-post-u-boundary", "C9", "#38",
            sum(r["post_u_wrong"] for r in rows) == exp["post_u_wrong"],
            f"post_u_wrong archive total is {exp['post_u_wrong']}")
        barrier_fields = ("u2_wait_steps", "u2_timeout", "barrier_timeout_total")
        barrier_cost = {p: tuple(sum(r[f] for r in rows if r["path"] == p)
                                 for f in barrier_fields) for p in sorted({r["path"] for r in rows})}
        s05_after_u = next((r for r in rows if r["case_id"] ==
                            "S05:pin_revalidate_u2_barrier:after_u"), {})
        unit_fields = ("delivered", "u2_wait_steps", "u2_timeout", "barrier_timeout_total",
                       "revalidation_blocked", "post_u_wrong")
        unit = tuple(s05_after_u.get(f) for f in unit_fields)
        add("C7-38-barrier-cost", "C7", "#38",
            barrier_cost == exp["barrier_cost"] and unit == exp["barrier_s05_after_u"],
            f"path costs expected {exp['barrier_cost']}, actual {barrier_cost}; "
            f"S05 barrier after_u expected {exp['barrier_s05_after_u']}, actual {unit}")
        add("H29d-38-aggregate-consistency", "C13", "#38",
            all(sum(path_totals[p][i] for p in paths) == totals[(0, 1, 3, 5, 6, 7)[i]]
                for i in range(len(path_fields))),
            "published per-path totals sum to the corresponding whole-table totals")

        base = shared35 if shared35 is not None else archives.get("#35")
        if base is not None:
            shared_paths = ("no_pin_u2_auth", "pin_revalidate_u2_auth", "pin_revalidate_u2_barrier", "pin_visible")
            shared_scenarios = ("S01", "S04", "S05", "X01", "X03", "X06")
            old = {(r["path"], r["scenario"], r["cut"]): r for r in base
                   if r["path"] in shared_paths and r["scenario"] in shared_scenarios}
            new = {(r["path"], r["scenario"], r["cut"]): r for r in rows
                   if r["path"] in shared_paths and r["scenario"] in shared_scenarios}
            fields35 = list(next(iter(base)))
            mismatches = sum(old.get(k) is None or any(old[k].get(f) != r.get(f) for f in fields35)
                             for k, r in new.items())
            add("A-38-35-shared", "C13", "#38", len(old) == len(new) == 72 and mismatches == 0,
                f"72 shared cells across all 39 #35 fields; mismatches={mismatches}")
    ids = [c.id for c in checks]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate check id")
    return AuditReport(checks)


def load_archive(path):
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _object_sha256(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def load_protocol49(root=ROOT):
    """Read frozen declarations and protected bytes, never import/run the experiment.

    The design-v2 expectation digest is pinned in EXPECTED, so the external design
    file is not required on another checkout. Configuration verification hashes the
    plan declaration; it does not claim to verify runtime implementation constants.
    """
    text = (root / "benchmark/pin-revalidate-recovery-faults-plan.md").read_text(encoding="utf-8")
    def block(label):
        match = re.search(r"^" + label + r"[^\n]*\n```json\n(.*?)\n```", text, re.M | re.S)
        if not match:
            raise ValueError(f"#49: missing {label}")
        return match[1]
    def declared(label):
        match = re.search(r"^" + label + r"=([0-9a-f]{64})$", text, re.M)
        return match[1] if match else None
    frozen = block("EXPECTATIONS_JSON")
    return {
        "expectations": json.loads(frozen),
        "expectations_bytes_sha256": hashlib.sha256(frozen.encode()).hexdigest(),
        "expectations_declared_sha256": declared("EXPECTATIONS_SHA256"),
        "configuration": json.loads(block("CONFIGURATION_JSON")),
        "config_declared_sha256": declared("CONFIG_SHA256"),
        "hypotheses": dict(re.findall(r"^### (H34[a-d]) — ([^：\n]+)：", text, re.M)),
        "protected_actual": {p: hashlib.sha256((root / p).read_bytes()).hexdigest()
                             for p in EXPECTED["#49"]["protected"]},
    }


def load_field_orders(*, include49=False):
    """Read protocol declarations only; do not import or execute either model."""
    orders = {}
    for arc, name in (("#38", "faults"), ("#46", "recovery")):
        text = (ROOT / f"benchmark/pin-revalidate-{name}-plan.md").read_text(encoding="utf-8")
        match = re.search(r"```json\s*\n(.*?)\n```", text, re.S)
        if not match:
            raise ValueError(f"{arc}: missing protocol JSON")
        orders[arc] = tuple(json.loads(match[1])["fields"])
    if include49:
        orders["#49"] = tuple(load_protocol49()["expectations"]["fields"])
    return orders


def _resolve_archives(values):
    chosen = {}
    for value in values or ARCHIVE_SPECS:
        if value in ARCHIVE_SPECS: chosen[value] = ROOT / ARCHIVE_SPECS[value]["file"]
        else:
            p = Path(value); matches = [a for a,s in ARCHIVE_SPECS.items() if Path(s["file"]).name == p.name]
            if not matches: raise ValueError(f"unknown archive: {value}")
            chosen[matches[0]] = p
    return chosen


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", nargs="+", help="archive ids (#22..#25, #28, #30, #35, #38, #46, #49) or JSONL paths")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        paths = _resolve_archives(args.archives)
        archives = {}; sizes = {}
        for arc, path in paths.items():
            data = path.read_bytes(); archives[arc] = [json.loads(x) for x in data.decode().splitlines() if x.strip()]
            sizes[arc] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        shared35 = None
        if "#38" in archives and "#35" not in archives:
            shared35 = load_archive(ROOT / ARCHIVE_SPECS["#35"]["file"])
        report = audit_archives(archives, sizes=sizes, shared35=shared35,
                                field_orders=load_field_orders(include49="#49" in archives) if {"#46", "#49"} & archives.keys() else None,
                                protocol49=load_protocol49() if "#49" in archives else None)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        print(f"validity audit: {exc}", file=sys.stderr); return 2
    if args.json: print(json.dumps(report.to_dict(), sort_keys=True))
    else:
        print("Scope: archived algebra only; not an independent DB/witness rerun.")
        print("Model: single process, deterministic integer steps, SQLite WAL, same transaction domain.")
        for c in report.checks: print(f"{c.result:13} {c.id}: {c.evidence}")
        print("Totals:", " ".join(f"{k}={v}" for k,v in sorted(report.totals.items())))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
