"""Deterministic, self-contained SVG for short CAN replays."""
from xml.sax.saxutils import escape

COLORS = {"urgent": "#1555a5", "routine": "#007968", "peer": "#77519c"}
INK = "#112e47"
MUTED = "#4c657a"
LATE = "#c03921"
X0, X1 = 172, 1052


def axis(span):
    """Pick at most ten whole-microsecond intervals with simple tick labels."""
    magnitude = 10 ** max(0, len(str(span)) - 2)
    step = next(k * magnitude for k in (1, 2, 5, 10) if 10 * k * magnitude >= span)
    return step, (span + step - 1) // step


def draw_svg(runs):
    """Draw (guard, transmissions) pairs on a shared relative clock."""
    first = min(tx.frame.release_us for _, ts in runs for tx in ts)
    end = max(ts[-1].end_us for _, ts in runs)
    step, ticks = axis(end - first)
    height = 200 + 92 * len(runs)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 {height}" '
           f'width="1100" height="{height}" role="img" aria-labelledby="title desc">',
           '<title id="title">CAN bus occupancy by guard window</title>',
           '<desc id="desc">Each row uses one guard. Triangles below frames mark '
           'deadline misses. Time starts at the first release.</desc>',
           '<rect width="100%" height="100%" rx="16" fill="#f8fafc"/>',
           '<g font-family="DejaVu Sans, Arial, sans-serif">']

    def label(x, y, value, size=14, color=MUTED, weight=400, anchor="start"):
        out.append(f'<text x="{x:.2f}" y="{y}" fill="{color}" font-size="{size}" '
                   f'font-weight="{weight}" text-anchor="{anchor}">{escape(str(value))}</text>')

    def marker(x, y):
        out.append(f'<path fill="{LATE}" d="M{x:.2f} {y}l6 10h-12z"/>')

    def position(time):
        return X0 + (X1 - X0) * ((time - first) / (step * ticks))

    label(36, 36, "CAN GUARD REPLAY    /    SIMULATION", 13, COLORS["routine"], 700)
    label(36, 76, "Bus occupancy", 29, INK, 700)
    for x, kind in zip((526, 644, 767), COLORS):
        out.append(f'<rect x="{x}" y="59" width="15" height="15" rx="3" fill="{COLORS[kind]}"/>')
        label(x + 23, 72, kind.title(), 15, INK)
    marker(870, 60)
    label(886, 72, "Missed deadline", 15, INK)
    label(36, 121, "GUARD", 13, MUTED, 700)
    for tick in range(ticks + 1):
        delta = tick * step
        x = position(first + delta)
        label(x, 121, f"{delta:,}" if delta < 10**8 else f"{delta:.1e}", anchor="middle")
        out.append(f'<path d="M{x:.2f} 133V{height - 70}" stroke="#d7e1ea" '
                   'stroke-dasharray="3 4"/>')
    for index, (guard, events) in enumerate(runs):
        y = 150 + 92 * index
        misses = sum(tx.missed for tx in events)
        label(36, y + 13, f"{guard:,} µs", 18, INK, 700)
        label(36, y + 36, f"{misses} late / {len(events)}")
        out.append(f'<rect x="{X0}" y="{y}" width="{X1-X0}" height="40" fill="#e5ebf1"/>')
        for tx in events:
            f = tx.frame
            x, right = position(tx.start_us), position(tx.end_us)
            width = right - x
            info = (f"0x{f.can_id:03X} {f.kind} | release {f.release_us}, "
                    f"start {tx.start_us}, end {tx.end_us}, "
                    f"response {tx.response_us}, deadline {f.deadline_us} µs")
            out.append(f'<g><title>{escape(info)}</title>')
            out.append(f'<rect x="{x:.5f}" y="{y}" width="{width:.5f}" height="40" '
                       f'fill="{COLORS[f.kind]}" stroke="#f8fafc" stroke-width="0.8"/>')
            mid = (x + right) / 2
            if width >= 43:
                label(mid, y + 25, f"{f.can_id:03X}", 14, "#ffffff", 700, "middle")
            if tx.missed:
                marker(mid, y + 44)
            out.append('</g>')
    label(36, height - 29, f"Elapsed time in µs from first release at {first:,} µs")
    label(X1, height - 29, "Labels show hexadecimal IDs where space allows", anchor="end")
    out.extend(["</g>", "</svg>"])
    return "\n".join(out) + "\n"
