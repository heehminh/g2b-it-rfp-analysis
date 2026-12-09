"""
요구사항 의미 검색 색인 — 이 PC의 SQLite 파일(settings.VECTOR_DB) + numpy, 서버 없음

- 한 요구사항 = 한 행: '명칭 정의' 를 로컬 Ollama(bge-m3)로 임베딩해 넣음
- 세부내용 문장(22만 개)은 넣지 않음: 이 PC에서 9시간쯤 걸림. 찾은 요구사항의 문장만 그때그때 다시 순위를 매김 (llm.rerank)
- 원본은 db.sqlite3. 이 색인은 지워도 embed_requirements 로 다시 만들 수 있음
- 같은 내용 문서(duplicate_of)의 요구사항은 넣지 않음 (style._req_index 와 같은 기준)

ChromaDB 를 쓰려 했으나 이 PC(Windows 11 26300)에서 chromadb 1.x 가 첫 저장 때 강제 종료되고(1.0.21·1.3.7·1.5.9,
메모리 모드도 같음), 0.x 는 Python 3.12 용 설치 파일이 없어 같은 함수(count·plan·delete·add·search)로 직접 구현함.
Chroma 가 되는 환경이면 이 파일만 바꾸면 됨.
"""
import json
import sqlite3
import threading
from contextlib import contextmanager

import numpy as np
from django.conf import settings

TEXT_MAX = 400  # 임베딩할 '명칭 정의' 최대 글자 수
_LOCK = threading.Lock()
_CACHE = {"key": None}


@contextmanager
def _db():
    """연결 → 끝나면 저장하고 닫음 (sqlite3 의 with 는 닫지 않아 Windows 에서 파일이 잠긴 채 남음)"""
    con = sqlite3.connect(str(settings.VECTOR_DB))
    try:
        con.execute("CREATE TABLE IF NOT EXISTS req_vec (pk INTEGER PRIMARY KEY, vec BLOB NOT NULL, "
                    "meta TEXT NOT NULL, doc TEXT NOT NULL)")
        yield con
        con.commit()
    finally:
        con.close()


def count() -> int:
    if not settings.VECTOR_DB.exists():
        return 0
    with _db() as con:
        return con.execute("SELECT COUNT(*) FROM req_vec").fetchone()[0]


def text_of(req) -> str:
    return f"{req.name} {req.definition}".strip()[:TEXT_MAX]


def meta_of(req) -> dict:
    p = req.project
    seen = p.first_seen if p else None
    notice = req.document.notice
    return {
        "req_id": req.req_id or "",
        "name": (req.name or "")[:200],
        "category": (req.category or "")[:100],
        "project": p.pk if p else 0,
        "field": (p.field if p else "") or "",
        "biz_type": (p.biz_type if p else "") or "",
        "month": seen.year * 100 + seen.month if seen else 0,  # YYYYMM, 없으면 0
        "org": (notice.demand_org or notice.org or "")[:200],
        "title": (notice.title or "")[:300],
    }


def wanted_queryset():
    from .models import Requirement

    from django.db.models import Q

    # 명칭·정의가 둘 다 비면 임베딩할 글이 없어 뺌 (안 빼면 매번 '새로 넣을 것'에 남아 매일 단계의 한도를 차지함)
    return (Requirement.objects.filter(document__duplicate_of__isnull=True)
            .exclude(Q(name="") & Q(definition="")))


def plan() -> tuple[list[int], list[int]]:
    """(새로 넣을 pk, 지울 pk). 다시 읽기(reparse)로 요구사항 행이 새로 만들어지면 pk 가 바뀌므로 비교해서 맞춤"""
    want = set(wanted_queryset().values_list("pk", flat=True))
    with _db() as con:
        have = {r[0] for r in con.execute("SELECT pk FROM req_vec")}
    return sorted(want - have), sorted(have - want)


def delete(pks: list[int]) -> None:
    with _db() as con:
        con.executemany("DELETE FROM req_vec WHERE pk = ?", [(int(p),) for p in pks])


def add(reqs: list, embeddings: list[list[float]]) -> None:
    rows = [(r.pk, np.asarray(e, dtype=np.float32).tobytes(), json.dumps(meta_of(r), ensure_ascii=False), text_of(r))
            for r, e in zip(reqs, embeddings)]
    with _db() as con:
        con.executemany("INSERT OR REPLACE INTO req_vec (pk, vec, meta, doc) VALUES (?, ?, ?, ?)", rows)


def _matrix():
    """(pk 배열, 정규화한 행렬, 메타 목록). 행 수·최대 pk 가 바뀌면 다시 읽음 (6만 개 ≈ 250MB)"""
    with _db() as con:
        key = (str(settings.VECTOR_DB),) + con.execute("SELECT COUNT(*), MAX(pk), SUM(pk) FROM req_vec").fetchone()
        with _LOCK:
            if _CACHE["key"] == key:
                return _CACHE["data"]
            rows = con.execute("SELECT pk, vec, meta FROM req_vec ORDER BY pk").fetchall()
    if not rows:
        data = (np.zeros(0, dtype=np.int64), np.zeros((0, 0), dtype=np.float32), [])
    else:
        mat = np.vstack([np.frombuffer(v, dtype=np.float32) for _, v, _ in rows])
        mat /= np.linalg.norm(mat, axis=1, keepdims=True).clip(min=1e-12)
        data = (np.array([p for p, _, _ in rows]), mat, [json.loads(m) for _, _, m in rows])
    with _LOCK:
        _CACHE.update(key=key, data=data)
    return data


def _match(meta: dict, where: dict) -> bool:
    """where 예: {"field": "ERP"}, {"month": {"$gte": 202601}}, {"field": {"$in": ["ERP", "업무포털"]}}"""
    ops = {"$eq": lambda a, b: a == b, "$ne": lambda a, b: a != b, "$gte": lambda a, b: a >= b,
           "$gt": lambda a, b: a > b, "$lte": lambda a, b: a <= b, "$lt": lambda a, b: a < b,
           "$in": lambda a, b: a in b}
    for k, cond in where.items():
        v = meta.get(k)
        conds = cond.items() if isinstance(cond, dict) else [("$eq", cond)]
        if not all(ops[op](v, arg) for op, arg in conds):
            return False
    return True


def search(embedding: list[float], k: int = 10, where: dict | None = None) -> list[dict]:
    """[{pk, score(코사인 유사도), ...메타데이터}] 높은 순"""
    if not count():
        return []
    pks, mat, metas = _matrix()
    q = np.asarray(embedding, dtype=np.float32)
    q /= max(float(np.linalg.norm(q)), 1e-12)
    scores = mat @ q
    if where:
        mask = np.fromiter((_match(m, where) for m in metas), dtype=bool, count=len(metas))
        scores = np.where(mask, scores, -np.inf)
    k = min(k, len(scores))
    top = np.argpartition(-scores, k - 1)[:k]
    top = top[np.argsort(-scores[top])]
    return [{"pk": int(pks[i]), "score": round(float(scores[i]), 3), **metas[i]} for i in top if np.isfinite(scores[i])]
