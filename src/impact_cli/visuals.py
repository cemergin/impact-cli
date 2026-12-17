"""Optional local three-panel change card. No network or image API required."""

from html import escape
from .cache import replace


def render(data, out, policy, mode, requested=False):
    if not policy["media"]:
        return None
    if mode == "off" or (mode == "allowed" and not requested):
        return "after.png" if (out / "after.png").is_file() else None
    panels = [
        ("01 / CHANGE", len(data["changes"]), "changed symbols"),
        ("02 / IMPACT", len(data["after"]["entries"]), "reachable entries"),
        (
            "03 / REVIEW",
            len(data["provenance"]["unverified"]),
            "items without receipts",
        ),
    ]
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 228" width="960" height="228" role="img" aria-label="Change, impact and verification"><rect width="960" height="228" fill="#172635"/>'
    ]
    for n, (title, count, label) in enumerate(panels):
        color = ("#f9e4bb", "#b8ebe2", "#d5d5ff")[n]
        svg.append(
            f'<g transform="translate({12 + 316 * n} 12)" font-family="sans-serif" fill="#172635"><path d="M8 0 H308 L300 204 H0Z" fill="{color}"/><text x="24" y="36" font-size="16" font-weight="bold">{escape(title)}</text><text x="24" y="126" font-size="74" font-weight="bold">{count}</text><text x="24" y="172" font-size="21">{escape(label)}</text></g>'
        )
    svg.append("</svg>")
    try:
        replace(out / "comic.svg", "".join(svg).encode())
        return "comic.svg"
    except OSError:
        return "after.png" if (out / "after.png").is_file() else None
