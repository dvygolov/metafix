"""
Exposure perturbation, inside a consistent bundle.

Naively randomising ExposureTime breaks the cross-checks (ShutterSpeedValue,
LightValue) that any EXIF reader derives. Instead we apply an EV-preserving
jitter: ExposureTime scales by 2^k while ISO scales by 2^-k, so scene brightness
(and every derived value) stays constant while the two numbers a camera would
actually vary do vary.
"""

from __future__ import annotations

import math

MIN_T = 1 / 8000
MAX_T = 1.0
MIN_ISO = 25
MAX_ISO = 12800

T_EXPOSURE = 0x829A   # ExposureTime
T_ISO = 0x8827        # ISOSpeedRatings
T_SHUTTER = 0x9201    # ShutterSpeedValue (APEX, SRATIONAL)


def perturb_exposure(blob, rnd) -> list[str]:
    et = blob.read_rationals(T_EXPOSURE)
    if not et or len(et) != 1 or et[0][1] == 0:
        return []
    iso = blob.read_uint(T_ISO)
    if not iso:
        return []
    t = et[0][0] / et[0][1]

    chosen = 0
    for k in (rnd.choice([-1, 1]), 0):
        t2 = t * (2 ** k)
        iso2 = iso * (2 ** (-k))
        if MIN_T <= t2 <= MAX_T and MIN_ISO <= iso2 <= MAX_ISO:
            chosen = k
            break
    if chosen == 0:
        return []

    t2 = t * (2 ** chosen)
    iso2 = int(round(iso * (2 ** (-chosen))))

    den = 1_000_000
    num = max(1, round(t2 * den))
    if not blob.set_rationals(T_EXPOSURE, [(num, den)]):
        return []
    blob.set_uint(T_ISO, iso2)

    # ShutterSpeedValue = -log2(exposure time), keep it in sync
    apex = -math.log2(t2)
    sden = 10_000
    blob.set_srationals(T_SHUTTER, [(round(apex * sden), sden)])

    return [f"ExposureTime={num}/{den}", f"ISO={iso2}", "ShutterSpeedValue synced"]
