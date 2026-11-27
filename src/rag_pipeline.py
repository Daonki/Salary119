import json
import os
import numpy as np
from pathlib import Path
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(Path(__file__).parent.parent / ".env")

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

VECTOR_DIR = Path(__file__).parent.parent / "data" / "vectors"


def load_vectordb():
    # vectordb_builder.py에서 저장해둔 두 파일을 불러오는 함수
    """저장된 벡터와 메타데이터 로드"""
    embeddings = np.load(VECTOR_DIR / "embeddings.npy")
    with open(VECTOR_DIR / "metadata.json", "r", encoding="utf-8") as f:
        metadata = json.load(f)
    return embeddings, metadata
    # embeddings.npy → numpy 배열로 로드 (shape: 299 × 1536)
    # metadata.json → 조문 텍스트 + 법령명 등 정보 로드


def get_query_embedding(query):
    # 사용자가 입력한 질문을 벡터로 변환하는 함수
    # vectordb_builder.py에서 조문 텍스트를 임베딩했던 것과 동일한 모델로 변환해야 유사도 비교가 가능
    """사용자 입력 텍스트를 임베딩"""
    response = client.embeddings.create(
        model="text-embedding-3-small",
        input=query
    )
    return np.array(response.data[0].embedding, dtype=np.float32)


def cosine_similarity(a, b): # 두 벡터가 얼마나 비슷한지 계산하는 함수
    # 벡터 a — 사용자 질문을 임베딩한 벡터 (query_embedding)
    # 벡터 b — 저장된 조문 하나를 임베딩한 벡터 (embeddings[i])
    """코사인 유사도 계산"""
    return np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b))
# 두 화살표가 같은 방향을 가리키면 → 유사도 1.0 (완전 일치)
# 두 화살표가 반대 방향을 가리키면 → 유사도 -1.0 (완전 불일치)
# 두 화살표가 직각을 이루면 → 유사도 0.0 (관련 없음)
# np.dot — 두 벡터의 내적 계산, np.linalg.norm — 벡터의 크기 계산


# 생활 용어 → 법률 용어 사전
# 법 조문에는 생활 용어가 없어서(예: "주휴수당"이라는 단어가 법에 없음, 법은 "유급휴일"),
# 질문에 생활 용어가 있으면 검색 전에 법률 용어를 덧붙인다.
# 오른쪽 법률 용어는 모두 실제 조문 텍스트에 있는 단어만 사용 (조문에 없는 단어는 붙여도 검색에 도움이 안 됨)
# 실험(experiments/compare_queries.py)에서 용어 차이로 실패한 사례만 넣음
TERM_DICT = {
    "주휴수당": "유급휴일 1주 소정근로시간 15시간",       # 근로기준법 제55조(휴일), 제18조③
    "망해": "파산 대지급금",                             # 임금채권보장법 제7조 (조문에는 '도산'이 아니라 '파산')
    "망했": "파산 대지급금",
    "소송": "소액사건 소액사건심판",                      # 소액사건심판법
}


def dict_terms(query):
    """질문에 들어 있는 생활 용어에 대응하는 법률 용어 목록"""
    extra = []
    for term, legal in TERM_DICT.items():
        if term in query and legal not in extra:
            extra.append(legal)
    return extra


def expand_query(query):
    """질문에 사전의 생활 용어가 있으면 대응하는 법률 용어를 뒤에 붙인다."""
    extra = dict_terms(query)
    return f"{query} ({' '.join(extra)})" if extra else query


def add_dict_terms(search_query, query):
    """이미 만든 검색어(예: LLM 재구성 결과) 뒤에 사전 용어를 덧붙인다."""
    extra = dict_terms(query)
    return f"{search_query} ({' '.join(extra)})" if extra else search_query


REFORMULATE_PROMPT = """당신은 한국 노동법 조문 검색을 돕는 도우미입니다.
사용자의 질문을 법령 조문 검색에 쓸 검색어로 바꿔 주세요.

검색 대상 법령: 근로기준법, 최저임금법, 근로자퇴직급여 보장법, 임금채권보장법, 소액사건심판법

규칙:
- 생활 용어나 구어체를 법령에서 실제로 쓰는 법률 용어로 바꾸세요. (예: 야근 수당 → 야간근로 가산임금)
- 질문에 없는 사실(금액, 기간, 퇴직 여부, 회사 상황 등)을 지어내지 마세요.
- 검색어만 공백으로 구분해 한 줄로 출력하세요. 설명이나 문장은 쓰지 마세요.
- 검색어는 3~8개 단어로 하세요."""


def reformulate_query(query):
    """LLM으로 질문을 법률 용어 검색어로 바꾼 뒤, 원래 질문 뒤에 붙인다 (용어 사전과 같은 방식으로 덧붙임)."""
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "system", "content": REFORMULATE_PROMPT},
                  {"role": "user", "content": query}],
        temperature=0,
    )
    keywords = response.choices[0].message.content.strip()
    return f"{query} ({keywords})"


def build_search_query(query, mode="dict"):
    """검색어 만들기. mode: "raw"(질문 그대로) / "dict"(용어 사전) / "llm"(LLM 재구성) / "dict+llm"(둘 다)"""
    if mode == "dict":
        return expand_query(query)
    if mode == "llm":
        return reformulate_query(query)
    if mode == "dict+llm":
        # LLM은 표현이 다양한 구어체에, 사전은 법 특유의 용어(주휴수당→유급휴일)에 강해서 같이 쓴다
        return add_dict_terms(reformulate_query(query), query)
    return query


def search_law(query, top_k=5, mode="dict"):
    """관련 법령 조문 검색. mode로 검색어 보강 방식을 고른다 (기본: 용어 사전)"""
    embeddings, metadata = load_vectordb() # 저장된 벡터와 메타데이터 로드(저장된 299개 벡터를 불러옴
    search_query = build_search_query(query, mode)
    query_embedding = get_query_embedding(search_query) # 보강한 질문을 임베딩 벡터로 변환

    # 전체 조문과 유사도 계산
    similarities = np.array([
        cosine_similarity(query_embedding, embeddings[i])
        for i in range(len(embeddings))
    ])
    # 모든 조문에 대해 사용자 질문과의 유사도 계산 → similarities 배열(길이 299짜리 유사도 점수 배열)에 저장 (shape: 299, 각 값은 -1.0 ~ 1.0 사이)

    # 상위 top_k 추출
    top_indices = np.argsort(similarities)[::-1][:top_k]
    # np.argsort(similarities) — 유사도 낮은 순으로 인덱스 정렬
    # [::-1] — 뒤집어서 높은 순으로
    # [:top_k] — 상위 top_k개만 추출

    results = []
    for idx in top_indices:
        meta = metadata[idx]["metadata"]
        # 가지번호가 있으면 "제43조의8"처럼 붙인다 (빠지면 제43조와 제43조의8이 같은 번호로 보임)
        조문표시 = f"제{meta['조문번호']}조" + (f"의{meta['가지번호']}" if meta.get("가지번호") else "")
        results.append({
            "score": float(similarities[idx]),
            "id": metadata[idx]["id"],
            "법령명": metadata[idx]["metadata"]["법령명"],
            "조문번호": metadata[idx]["metadata"]["조문번호"],
            "조문표시": 조문표시,
            "조문제목": metadata[idx]["metadata"]["조문제목"],
            "text": metadata[idx]["text"]
        })
        # 상위 조문들의 유사도 점수 + 메타데이터를 딕셔너리로 묶어서 반환.
    return results


def generate_response(query, search_results):
    """검색된 법령을 바탕으로 GPT 답변 생성"""
    context = ""
    for r in search_results:
        context += f"[{r['법령명']} {r['조문표시']} {r['조문제목']}]\n{r['text']}\n\n"
        # 검색된 조문들을 답변 생성에 활용할 수 있도록 하나의 문자열로 합침. 각 조문은 법령명, 조문번호, 조문제목, 조문텍스트로 구성되어 있음

    prompt = f"""당신은 임금체불 피해 근로자를 돕는 AI 법률 어시스턴트입니다.
아래 법령 조문을 참고하여 사용자의 질문에 답변해주세요.
법령에 없는 내용은 추측하지 말고, 전문적인 법률 판단이 필요한 경우 노무사나 법률구조공단 상담을 안내하세요.

[참고 법령]
{context}

[사용자 질문]
{query}

[답변]"""

    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": prompt}],
        temperature=0.3 # 답변의 창의성 조절. 낮을수록 더 사실적이고 일관된 답변이 나옴
    )

    return response.choices[0].message.content #  GPT 답변 텍스트만 추출


if __name__ == "__main__":
    # 테스트
    query = "임금을 못 받았을 때 어떻게 해야 하나요?"
    print(f"질문: {query}\n")

    print("관련 법령 검색 중...")
    results = search_law(query, top_k=3)

    print("\n[검색된 법령]")
    for r in results:
        print(f"  - {r['법령명']} {r['조문표시']} {r['조문제목']} (유사도: {r['score']:.3f})")

    print("\n[AI 답변 생성 중...]")
    answer = generate_response(query, results)
    print(f"\n{answer}")