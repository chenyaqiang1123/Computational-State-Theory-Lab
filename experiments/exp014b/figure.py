"""Render the main study's cost difference without external graphics packages."""

import json
from pathlib import Path

ROOT = Path(__file__).parent / "results"


def render():
    data = json.loads((ROOT / "placement.json").read_text())

    def x(w):
        return 105 + 83 * w

    def y(value):
        return 213 - 2.74 * value

    def delta(row, w):
        return row["extra_reads_delta"] + w * row["writes_delta"]

    agent = data["toolagent"]["14002"]
    cross = -agent["extra_reads_delta"] / agent["writes_delta"]
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1030 566" width="1030" height="566">',
        "<title>主场景成本差随修复写入相对成本的变化</title>",
        '<rect width="1030" height="566" fill="#ffffff"/>',
        '<g font-family="Noto Sans CJK SC, Microsoft YaHei, sans-serif" fill="#192e46">',
    ]

    def label(a, b, text, size=16, color="#192e46", align="start", bold=False):
        weight = 700 if bold else 400
        out.append(
            f'<text x="{a}" y="{b}" font-size="{size}" fill="{color}" text-anchor="{align}" font-weight="{weight}">{text}</text>'
        )

    def line(a, b, c, d, color="#dbe2ea", width=1, dash="none"):
        out.append(
            f'<line x1="{a}" y1="{b}" x2="{c}" y2="{d}" stroke="{color}" stroke-width="{width}" stroke-dasharray="{dash}"/>'
        )

    label(36, 41, "相对八次命中规则，CST 只在部分条件下节约成本", 27, bold=True)
    label(
        36,
        74,
        "纵轴为 CST 成本减去 8 次命中阈值策略成本，低于零表示 CST 更省。单位为一次降级读的额外开销。",
        16,
        "#465d70",
    )
    for v in range(-80, 41, 20):
        line(
            x(0),
            y(v),
            x(10),
            y(v),
            "#7c91a3" if v == 0 else "#e4eaf0",
            2 if v == 0 else 1,
        )
        label(90, y(v) + 5, f"{v:+d}" if v else "0", 15, "#496079", "end")
    for w in range(11):
        label(x(w), 470, w, 15, "#496079", "middle")
    line(x(3), y(40), x(3), y(-80), "#7992a9", 1.3, "4 4")
    label(x(3) + 10, 119, "主场景 r = 3", 15, "#496079")
    for name, title, color in (
        ("conversation", "对话", "#b94a20"),
        ("toolagent", "工具型智能体", "#00786f"),
    ):
        series = data[name]
        row = series["14002"]
        for seed, other in series.items():
            if seed != "14002":
                line(
                    x(0),
                    y(delta(other, 0)),
                    x(10),
                    y(delta(other, 10)),
                    "#f3d1c5" if name == "conversation" else "#9dcec9",
                    1,
                )
        line(x(0), y(delta(row, 0)), x(10), y(delta(row, 10)), color, 3.5)
        n = delta(row, 3)
        out.append(f'<circle cx="{x(3)}" cy="{y(n)}" r="5" fill="{color}"/>')
        label(
            x(3) + 14, y(n) + (40 if n < 0 else -18), f"{n:+.2f}", 17, color, bold=True
        )
        label(
            x(9.9),
            y(delta(row, 9.9)) + (-14 if n > 0 else -52),
            title,
            18,
            color,
            "end",
            True,
        )
    out.append(
        f'<circle cx="{x(cross)}" cy="{y(0)}" r="5.8" fill="#fff" stroke="#00786f" stroke-width="3"/>'
    )
    line(x(cross) - 3, y(0) + 7, x(cross) - 48, y(0) + 63, "#00786f", 1.5)
    label(
        x(cross) - 49, y(0) + 86, f"持平 r = {cross:.2f}", 17, "#00786f", "middle", True
    )
    label(
        520,
        501,
        "r = 一次分片修复写成本 / 一次降级读的额外成本",
        17,
        align="middle",
        bold=True,
    )
    label(
        36,
        542,
        "EXP-014B    16,384 块，单次故障最多修复 32 片。细线为另四种故障分组。固定决策后重新计价，未测硬件时延。",
        15,
        "#465d70",
    )
    out.append("</g></svg>")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    print(render(), end="")
