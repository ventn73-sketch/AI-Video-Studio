"""Deterministic one-to-one face-track assignment, no external dependencies."""
from __future__ import annotations


def assign(scores, threshold=0.36, margin=0.06):
    """Rows are source-video identities, columns are detections; reject ambiguity.

    Never reuse a detection or swap a near-tie. The input is cosine similarity
    to anchors from the selected frame, not the previous swapped output.
    """
    if not scores or not scores[0]:
        return {}
    cols=len(scores[0]); candidates=[]
    if any(len(row)!=cols for row in scores): raise ValueError('Ragged scores')
    for track,row in enumerate(scores):
        ranked=sorted(range(cols),key=lambda j:row[j],reverse=True)
        j=ranked[0]; best=row[j]
        if best<threshold or (cols>1 and best-row[ranked[1]]<margin):continue
        other=max((scores[i][j] for i in range(len(scores)) if i!=track),default=-1.0)
        if best-other<margin:continue
        candidates.append((best,track,j))
    matched={}; used=set()
    for _,i,j in sorted(candidates,reverse=True):
        if i not in matched and j not in used:matched[i]=j;used.add(j)
    return matched
