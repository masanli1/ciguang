"""FSRS-5 spaced-repetition scheduler (the "forgetting algorithm").

The model tracks two per-card numbers:
  S  stability   — days until recall probability decays to 90%
  D  difficulty  — 1..10, how hard the item is for this learner

Recall probability after t days follows a power curve
  R(t) = (1 + F * t / S) ^ DECAY ,  F = 19/81, DECAY = -0.5
so by construction R(t = S) = 0.9.  The next interval is the t at which
R equals the requested retention target.
"""
import math

DECAY = -0.5
FACTOR = 19.0 / 81.0

# FSRS-5 default parameters (19 weights, trained on the open review dataset)
W = [0.40255, 1.18385, 3.173, 15.69105, 7.1949, 0.5345, 1.4604, 0.0046,
     1.54575, 0.1192, 1.01925, 1.9395, 0.11, 0.29605, 2.2698, 0.2315,
     2.9898, 0.51655, 0.6621]

MIN_S, MAX_S = 0.1, 36500.0
MIN_D, MAX_D = 1.0, 10.0

NEW, LEARNING, REVIEW, RELEARNING = 0, 1, 2, 3

GRADES = {1: "忘记", 2: "模糊", 3: "记得", 4: "简单"}


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def retrievability(elapsed_days, s):
    if s <= 0:
        return 0.0
    return (1.0 + FACTOR * max(0.0, elapsed_days) / s) ** DECAY


def init_stability(grade):
    return _clamp(W[grade - 1], MIN_S, 100.0)


def init_difficulty(grade):
    return _clamp(W[4] - math.exp(W[5] * (grade - 1)) + 1.0, MIN_D, MAX_D)


def next_difficulty(d, grade):
    d2 = d - W[6] * (grade - 3)
    # mean-revert towards the difficulty of an "Easy" first answer
    d2 = W[7] * init_difficulty(4) + (1.0 - W[7]) * d2
    return _clamp(d2, MIN_D, MAX_D)


def next_stability_recall(s, d, r, grade):
    hard = W[15] if grade == 2 else 1.0
    easy = W[16] if grade == 4 else 1.0
    inc = (math.exp(W[8]) * (11.0 - d) * (s ** -W[9])
           * (math.exp((1.0 - r) * W[10]) - 1.0) * hard * easy)
    return _clamp(s * (1.0 + inc), MIN_S, MAX_S)


def next_stability_forget(s, d, r):
    s2 = (W[11] * (d ** -W[12]) * ((s + 1.0) ** W[13] - 1.0)
          * math.exp(W[14] * (1.0 - r)))
    return _clamp(s2, MIN_S, MAX_S)


def short_term_stability(s, grade):
    return _clamp(s * math.exp(W[17] * (grade - 3 + W[18])), MIN_S, MAX_S)


def interval_days(s, desired_retention=0.9):
    """Days until recall probability drops to `desired_retention`."""
    r = _clamp(desired_retention, 0.70, 0.99)
    return _clamp(s * (r ** (1.0 / DECAY) - 1.0) / FACTOR, 0.0, MAX_S)


def grade_card(card, grade, now, desired_retention=0.9):
    """Apply a review to `card` and return the updated card dict.

    card fields: state, stability, difficulty, due, last_review, reps, lapses
    """
    state = card.get("state", NEW)
    s = card.get("stability") or 0.0
    d = card.get("difficulty") or 0.0
    last = card.get("last_review") or 0.0

    if state == NEW:
        s = init_stability(grade)
        d = init_difficulty(grade)
        r = None
        elapsed = 0.0
    else:
        elapsed = max(0.0, (now - last) / 86400.0) if last else 0.0
        r = retrievability(elapsed, s)
        if state in (LEARNING, RELEARNING) and elapsed < 1.0:
            s = short_term_stability(s, grade)
        elif grade == 1:
            s = next_stability_forget(s, d, r)
        else:
            s = next_stability_recall(s, d, r, grade)
        d = next_difficulty(d, grade)

    out = dict(card)
    out.update({"stability": round(s, 4), "difficulty": round(d, 4),
                "last_review": now, "reps": (card.get("reps") or 0) + 1})

    if grade == 1:
        out["lapses"] = (card.get("lapses") or 0) + 1

    learn_step = 600.0  # 10 minutes

    if state == NEW:
        if grade >= 3:
            out["state"] = REVIEW
            out["due"] = now + interval_days(s, desired_retention) * 86400.0
        else:
            out["state"] = LEARNING
            out["due"] = now + learn_step
    elif state in (LEARNING, RELEARNING):
        if grade >= 3:
            out["state"] = REVIEW
            out["due"] = now + interval_days(s, desired_retention) * 86400.0
        else:
            out["state"] = state
            out["due"] = now + learn_step
    else:  # REVIEW
        if grade == 1:
            out["state"] = RELEARNING
            out["due"] = now + learn_step
        else:
            out["state"] = REVIEW
            out["due"] = now + interval_days(s, desired_retention) * 86400.0

    out["interval"] = max(0.0, (out["due"] - now) / 86400.0)
    return out


def predict_intervals(card, now, desired_retention=0.9):
    """Interval for each grade, for the button hints in the UI."""
    res = {}
    for g in (1, 2, 3, 4):
        c = dict(card)
        upd = grade_card(c, g, now, desired_retention)
        secs = upd["due"] - now
        res[g] = secs
    return res


def fmt_interval(secs):
    if secs < 3600:
        return f"{max(1, round(secs / 60))} 分钟"
    if secs < 86400:
        return f"{round(secs / 3600)} 小时"
    d = secs / 86400.0
    if d < 30:
        return f"{round(d)} 天"
    if d < 365:
        return f"{round(d / 30)} 个月"
    return f"{d / 365:.1f} 年"
