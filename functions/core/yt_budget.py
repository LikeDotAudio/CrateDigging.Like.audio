"""Share download_cart's YouTube request budget with interactive playback (B-06, light).

download_cart._yt_gate() blocks for 3-60 s between requests, which a click-to-play GET can't afford, so the
player uses try_acquire(): it never sleeps; it refuses while the cart is paused for a YouTube rate limit and
otherwise records the request in the cart's hourly window so both paths count against one budget.
"""
import time


def try_acquire():
    try:
        from functions.enrichment import download_cart as cart
    except Exception:
        return True
    if cart.paused():
        return False
    try:
        with cart._gate_lock:
            now = time.time()
            cart._gate["recent"] = [t for t in cart._gate["recent"] if now - t < 3600]
            cart._gate["recent"].append(now)
    except Exception:
        pass
    return True
