import math
def merge_sorted(a, b, key=lambda x: x):
    """Merge two already-sorted lists into one sorted list in O(len(a) + len(b)).
    Ties go to `a` first so the merge is stable.
    """
    i, j = 0, 0
    out = []
    while i < len(a) and j < len(b):
        if key(a[i]) <= key(b[j]):
            out.append(a[i])
            i += 1
        else:
            out.append(b[j])
            j += 1
    out.extend(a[i:])
    out.extend(b[j:])
    return out


def second_highest_fare(fares):
    """Return the second-largest distinct value in `fares`, or None if fewer than 2 distinct values."""
    first = None
    second = None
    for val in fares:
        if first is None or val > first:
            second = first                              
            first = val
        elif val != first and (second is None or val > second):
            second = val
    return second


def duplicate_bookings(bookings):
    """Return sorted list of (passenger_id, trip_id) pairs that appear more than once."""
    counts = {}
    for b in bookings:
        pair = (b["passenger_id"], b["trip_id"])
        counts[pair] = counts.get(pair, 0) + 1
    return sorted(pair for pair, count in counts.items() if count > 1)


def pairs_for_budget_nested(fares, budget):
    """Return (pairs, comparisons) using two nested loops in O(n^2)."""
    pairs = []
    comparisons = 0
    n = len(fares)
    for i in range(n):
        for j in range(i + 1, n):
            comparisons += 1
            if fares[i] + fares[j] == budget:
                pairs.append((i, j))
    return pairs, comparisons


def pairs_for_budget_hashed(fares, budget):
    """Return (pairs, lookups) using a dictionary mapping fare -> list of earlier indices."""
    seen = {}
    pairs = []
    lookups = 0
    for j, val in enumerate(fares):
        need = budget - val
        lookups += 1
        if need in seen:
            for i in seen[need]:
                pairs.append((i, j))
        seen.setdefault(val, []).append(j)
    pairs.sort()
    return pairs, lookups

def cosine_similarity(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    mag_a = math.sqrt(sum(x * x for x in a))
    mag_b = math.sqrt(sum(y * y for y in b))
    if mag_a == 0.0 or mag_b == 0.0:
        return 0.0
    return dot / (mag_a * mag_b)