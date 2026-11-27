"""
질문 표현 비교 실험: 같은 상황을 '딱딱한 질문'과 '구어체 질문'으로 물었을 때 검색 결과가 어떻게 달라지는지 본다.

- 임베딩 API만 호출 (답변 생성 X) → 비용 거의 없음
- 기대 조문은 작성자가 판단한 "이 상황이면 나와야 할 조문" (정답셋이 아니라 참고 기준)
- 결과: experiments/results/query_compare_detail.csv (질문별 상위 5개), query_compare_summary.csv (질문별 요약)

실행 (프로젝트 루트에서):  python experiments/compare_queries.py
"""
import csv
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT / "src"))
from rag_pipeline import client, expand_query, load_vectordb, reformulate_query  # noqa: E402

TOP_K = 5
OUT_DIR = Path(__file__).resolve().parent / "results"

# (상황, 기대 조문 ID 목록, [(표현 종류, 질문), ...])
CASES = [
    ("임금 미지급", ["근로기준법_43", "근로기준법_36", "근로기준법_43의8", "근로기준법_109"], [
        ("딱딱", "임금 체불 시 근로자가 취할 수 있는 법적 조치"),
        ("구어체", "사장님이 3달째 월급을 안 줘요"),
        ("구어체", "3개월째 월급을 못받고 있습니다 사장이 연락을 안받아요"),  # 1편 화면 캡처에 쓴 질문
    ]),
    ("퇴직금 미지급", ["근로자퇴직급여 보장법_9", "근로기준법_36"], [
        ("딱딱", "퇴직 후 퇴직금 지급 기한과 미지급 시 조치"),
        ("구어체", "회사 그만뒀는데 퇴직금을 아직도 안 줘요"),
    ]),
    ("최저임금 미달", ["최저임금법_6"], [
        ("딱딱", "최저임금보다 낮은 임금을 지급받은 경우"),
        ("구어체", "알바하는데 시급을 8천원밖에 안 줘요"),
    ]),
    ("지연이자", ["근로기준법_37"], [
        ("딱딱", "미지급 임금에 대한 지연이자 청구"),
        ("구어체", "월급 늦게 준 거 이자도 받을 수 있나요"),
    ]),
    ("도산·대지급금", ["임금채권보장법_7"], [
        ("딱딱", "사업주 도산 시 대지급금 청구"),
        ("구어체", "회사가 망해서 밀린 월급을 못 받게 생겼어요"),
    ]),
    ("주휴수당", ["근로기준법_55"], [
        ("딱딱", "주휴수당 지급 요건"),
        ("구어체", "알바도 주휴수당 받을 수 있어요?"),
    ]),
    ("소액 소송", ["소액사건심판법_1", "소액사건심판법_2"], [
        ("딱딱", "체불 임금 청구를 위한 소액사건 소송 절차"),
        ("구어체", "몇백만원 받으려고 소송하려면 어떻게 해야 돼요"),
    ]),
]


def embed_all(texts):
    """질문 전체를 한 번의 요청으로 임베딩 (조문 임베딩과 같은 모델)"""
    res = client.embeddings.create(model="text-embedding-3-small", input=texts)
    return np.array([d.embedding for d in res.data], dtype=np.float32)


def rank_query(qv, embeddings, norms, metadata, expected):
    """질문 벡터 하나로 상위 TOP_K를 뽑고, 기대 조문의 첫 순위를 돌려준다."""
    sims = embeddings @ qv / (norms * np.linalg.norm(qv))   # rag_pipeline.search_law와 같은 코사인 유사도
    top = np.argsort(sims)[::-1][:TOP_K]
    rows, hit_rank = [], None
    for rank, idx in enumerate(top, 1):
        m = metadata[idx]
        meta = m["metadata"]
        조문 = f"제{meta['조문번호']}조" + (f"의{meta['가지번호']}" if meta.get("가지번호") else "")
        is_expected = m["id"] in expected
        if is_expected and hit_rank is None:
            hit_rank = rank
        rows.append({"순위": rank, "법령": meta["법령명"], "조문": 조문, "조문제목": meta["조문제목"],
                     "유사도": round(float(sims[idx]), 3), "기대조문여부": "O" if is_expected else ""})
    return rows, hit_rank


def main():
    embeddings, metadata = load_vectordb()
    norms = np.linalg.norm(embeddings, axis=1)

    print("LLM 재구성 중... (질문마다 gpt-4o-mini 1회 호출)")
    queries = []
    for case, expected, qs in CASES:
        for kind, q in qs:
            queries.append((case, expected, kind, {"원문": q, "사전": expand_query(q), "LLM": reformulate_query(q)}))

    # 세 방식의 검색어를 한 번에 임베딩 (같은 문장은 한 번만)
    texts = sorted({t for *_, sq in queries for t in sq.values()})
    vec = dict(zip(texts, embed_all(texts)))

    def label(r):
        return r if r else f"{TOP_K}위 밖"

    def top1(rows):
        return f"{rows[0]['법령']} {rows[0]['조문']} {rows[0]['조문제목']} ({rows[0]['유사도']})"

    detail_rows, summary_rows = [], []
    for case, expected, kind, sq in queries:
        q = sq["원문"]
        result = {mode: rank_query(vec[text], embeddings, norms, metadata, expected) for mode, text in sq.items()}
        for mode, (rows, _) in result.items():
            if mode == "사전" and sq["사전"] == q:
                continue   # 사전에 걸리는 단어가 없으면 원문과 결과가 같으므로 생략
            for r in rows:
                detail_rows.append({"상황": case, "표현": kind, "질문": q, "방식": mode, "검색어": sq[mode], **r})
        summary_rows.append({
            "상황": case, "표현": kind, "질문": q,
            "순위_원문": label(result["원문"][1]),
            "순위_사전": label(result["사전"][1]),
            "순위_LLM": label(result["LLM"][1]),
            "검색어_사전": sq["사전"] if sq["사전"] != q else "(해당 없음)",
            "검색어_LLM": sq["LLM"],
            "1위_원문": top1(result["원문"][0]),
            "1위_사전": top1(result["사전"][0]),
            "1위_LLM": top1(result["LLM"][0]),
            "기대조문": ", ".join(expected),
        })

    OUT_DIR.mkdir(exist_ok=True)
    for name, rows in [("query_compare_detail.csv", detail_rows), ("query_compare_summary.csv", summary_rows)]:
        with open(OUT_DIR / name, "w", encoding="utf-8-sig", newline="") as f:   # utf-8-sig: 엑셀에서 한글 안 깨지게
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)

    print(f"\n{'상황':<10} {'표현':<4} {'원문':<7} {'사전':<7} {'LLM':<7} 질문")
    for r in summary_rows:
        mark = "" if r["검색어_사전"] == "(해당 없음)" else "  (사전 적용)"
        print(f"{r['상황']:<10} {r['표현']:<4} {str(r['순위_원문']):<8} {str(r['순위_사전']):<8} "
              f"{str(r['순위_LLM']):<8} {r['질문']}{mark}")
    print("\n[LLM 재구성 검색어]")
    for r in summary_rows:
        print(f"  {r['검색어_LLM']}")
    print(f"\n저장: {OUT_DIR / 'query_compare_summary.csv'}")
    print(f"      {OUT_DIR / 'query_compare_detail.csv'}")


if __name__ == "__main__":
    main()
