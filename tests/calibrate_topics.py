"""Print how similar topics look, to tune the 'same topic?' threshold.

Usage: python tests/calibrate_topics.py   (reads the memory in ONEMEMORY_DIR)
"""

import numpy as np

from onememory.store import Store


def main() -> None:
    s = Store()
    s.embed(["warmup"])
    names = {t["id"]: t["name"][:30] for t in s.list_topics()}
    vecs = {tid: s.topic_vector(tid) for tid in names}
    vecs = {k: v for k, v in vecs.items() if v is not None}
    ids = list(vecs)
    pairs = sorted(
        ((float(vecs[a] @ vecs[b]), a, b) for i, a in enumerate(ids) for b in ids[i + 1 :]),
        reverse=True,
    )
    scores = np.array([p[0] for p in pairs])
    print(
        f"pairs {len(scores)} mean {scores.mean():.3f} p50 {np.median(scores):.3f} "
        f"p90 {np.percentile(scores, 90):.3f} p97 {np.percentile(scores, 97):.3f}"
    )
    for score, a, b in pairs[:16]:
        print(f"{score:.3f}  {names[a]} | {names[b]}")


if __name__ == "__main__":
    main()
