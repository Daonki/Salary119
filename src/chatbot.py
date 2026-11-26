import streamlit as st
import os
import json
from pathlib import Path
from dotenv import load_dotenv
from openai import OpenAI
from datetime import date

today = date.today()
today_str = f"{today.year}년 {today.month}월 {today.day}일"

load_dotenv(Path(__file__).parent.parent / ".env")

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

REQUIRED_INFO = [
    "고용형태",
    "근무시작일",
    "마지막임금수령월",
    "월급날",
    "시급또는월급",
    "주당근무시간",
    "일일근무시간",
    "재직여부",
    "근로계약서여부"
]

def extract_info_from_message(conversation_history, previous_info=None):
    messages = [
        {
            "role": "system",
            "content": f"""당신은 임금체불 피해자 정보를 수집하는 AI입니다.
대화 내용을 분석해서 아래 항목 중 언급된 정보를 JSON으로 추출하세요.

가장 중요한 규칙 (다른 모든 규칙보다 우선):
- 사용자(user)가 직접 말한 정보만 추출하세요. 상담사(assistant)가 한 말은 근거로 쓰지 마세요.
- 사용자가 말하지 않은 항목은 반드시 null로 두세요. 추측하거나 그럴듯한 값을 채우지 마세요.
- 시급또는월급: 사용자가 금액을 말했거나 "최저임금을 받았다"고 직접 말한 경우에만 채우세요.
  금액 언급이 없으면 최저임금 표를 보고 채우지 말고 null로 두세요.
- 재직여부: "그만뒀다", "퇴사했다", "아직 다닌다"처럼 직접 말한 경우에만 채우세요.
  월급을 못 받았다는 말만으로 퇴직이라고 판단하지 마세요.
- 날짜에서 사용자가 일(日)을 말하지 않았으면 YYYY-MM 형식으로 두고, 일을 임의로 붙이지 마세요.

추출할 항목:
- 고용형태: 정규직/알바/프리랜서/외국인근로자 중 하나
- 근무시작일: 날짜까지 알면 YYYY-MM-DD, 월까지만 알면 YYYY-MM 형식
- 마지막임금수령월:
  - 날짜까지 알면 YYYY-MM-DD 형식
  - 월까지만 알면 YYYY-MM 형식
  - 모르면 null
- 월급날: 숫자만 (예: 25)
- 시급또는월급: 숫자만 (원 단위)
- 주당근무시간: 숫자만
- 일일근무시간: 숫자만
- 재직여부: 재직중/퇴직 중 하나, 사용자가 직접 말하지 않았으면 null
  - 예: "올해 9월부터 월급을 못 받았어요" → null (재직 여부를 말하지 않음)
  - 예: "지난달에 그만뒀는데 마지막 월급을 못 받았어요" → 퇴직
  - 예: "지금도 다니고 있는데 월급이 밀렸어요" → 재직중
- 근로계약서여부: 있음/없음/모름 중 하나

연도별 최저임금 (시급 기준):
- 2020년: 8,590원
- 2021년: 8,720원
- 2022년: 9,160원
- 2023년: 9,620원
- 2024년: 9,860원
- 2025년: 10,030원
- 2026년: 10,320원

오늘 날짜는 {today_str}입니다. 현재 연도는 {today.year}년입니다.
반드시 이 날짜를 기준으로 상대적 날짜를 계산하세요.
- "작년" = {today.year - 1}년
- "올해" = {today.year}년
- "작년 5월" = {today.year - 1}-05
- "올해 1월" = {today.year}-01
- "작년 11월부터 못 받았다" = 마지막 수령월은 {today.year - 1}-10
절대 {today.year - 4}년이나 그 이전 연도로 계산하지 마세요.

사용자가 "최저임금"이라고 언급하면 근무 기간 기준 해당 연도의 최저임금으로 시급을 설정하세요.
근무 기간이 여러 연도에 걸쳐있으면 가장 최근 연도의 최저임금을 사용하세요.

마지막임금수령월 추출 규칙:
- "N월부터 월급을 못 받았다" = 마지막 수령월은 N-1월
- "3개월째 못 받았다" = 오늘 날짜 기준 3개월 전 월
- "작년 11월부터 못 받았다" = 마지막 수령월은 {today.year - 1}-10
- 위처럼 몇 월인지(또는 몇 개월째인지) 직접 말한 경우에만 채우세요.
  "마지막 달 월급", "최근 월급", "마지막 월급"처럼 몇 월인지 알 수 없는 표현이면 null로 두세요.
  - 예: "지난주에 그만뒀는데 마지막 달 월급을 못 받았어요" → null (몇 월인지 말하지 않음)
  - 마지막임금수령월은 '받은' 달입니다. '못 받은' 달을 넣지 마세요.

중요: 다음을 명확히 구분하세요.
- 근무시작일: 일을 시작한 날
- 근무종료일: 일을 그만둔 날 (마지막임금수령월과 다름)
- 마지막임금수령월: 마지막으로 임금을 받은 월 ("N월부터 못 받았다" = N-1월)
"올해 1월까지 일했어요" = 근무종료일이지 마지막임금수령월이 아님

JSON 형식으로만 답변하세요. 다른 텍스트 없이."""
        }
    ]

    for msg in conversation_history:
        messages.append(msg)

    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=messages,
        temperature=0,
        # 코드 블록(```json) 없이 순수 JSON만 받도록 강제 (감싸서 오면 파싱 실패 → 전부 None이 됐음)
        response_format={"type": "json_object"}
    )

    try:
        info = json.loads(response.choices[0].message.content)
        print(f"[추출 결과] {json.dumps(info, ensure_ascii=False)}")  # 디버그: 터미널에서 추출값 확인
        return info
    except Exception as e:
        print(f"JSON 파싱 에러: {e}")
        print(f"응답 내용: {response.choices[0].message.content}")
        # 실패해도 지금까지 모은 정보는 지우지 않고 유지
        return previous_info or {item: None for item in REQUIRED_INFO}


def get_next_response(conversation_history, collected_info):
    missing_info = [k for k, v in collected_info.items() if v is None]

    system_prompt = f"""당신은 임금체불 피해자를 돕는 친절한 AI 상담사입니다.
자연스러운 대화로 필요한 정보를 수집하세요.

현재까지 수집된 정보:
{json.dumps(collected_info, ensure_ascii=False, indent=2)}

아직 수집 안 된 정보: {missing_info}

규칙:
1. 아직 수집 안 된 정보가 있으면 가장 중요한 것 하나만 물어보세요
2. 모든 정보가 수집됐으면 반드시 "정보 수집이 완료되었습니다. 이제 분석을 시작하겠습니다! ✅" 라고 말하세요
3. 사용자가 모른다고 하면 넘어가세요
4. 짧고 친절하게 답변하세요
5. 법률 용어보다 쉬운 말을 쓰세요
6. 마지막임금수령월이 이미 수집됐으면 다시 물어보지 마세요
7. 재직여부가 이미 수집됐으면 다시 물어보지 마세요"""

    messages = [{"role": "system", "content": system_prompt}]
    messages.extend(conversation_history)

    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=messages,
        temperature=0.5
    )

    return response.choices[0].message.content


st.set_page_config(page_title="급여119 챗봇", page_icon="🚨", layout="wide")

st.title("🚨 급여119")
st.caption("임금체불 피해자를 위한 AI 상담 서비스")

if "messages" not in st.session_state:
    st.session_state.messages = []
    st.session_state.collected_info = {item: None for item in REQUIRED_INFO}
    st.session_state.info_complete = False
    first_message = "안녕하세요! 😊 저는 임금체불 피해 대응을 도와드리는 AI 상담사입니다.\n\n어떤 상황이신지 편하게 말씀해 주세요. 상황을 들어보고 필요한 정보를 안내해 드릴게요."
    st.session_state.messages.append({"role": "assistant", "content": first_message})

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

if st.session_state.info_complete:
    st.divider()
    st.subheader("📊 수집된 정보")
    info = st.session_state.collected_info
    col1, col2 = st.columns(2)
    with col1:
        st.write(f"**고용형태:** {info.get('고용형태', '-')}")
        st.write(f"**근무시작일:** {info.get('근무시작일', '-')}")
        st.write(f"**마지막 임금 수령월:** {info.get('마지막임금수령월', '-')}")
        st.write(f"**월급날:** {info.get('월급날', '-')}일")
        st.write(f"**시급/월급:** {info.get('시급또는월급', '-')}")
    with col2:
        st.write(f"**주당 근무시간:** {info.get('주당근무시간', '-')}")
        st.write(f"**일일 근무시간:** {info.get('일일근무시간', '-')}")
        st.write(f"**재직 여부:** {info.get('재직여부', '-')}")
        st.write(f"**근로계약서:** {info.get('근로계약서여부', '-')}")

    if st.button("📋 대응 가이드 및 서식 생성하기", type="primary"):
        st.info("🔧 RAG 검색 및 서식 생성 연결 예정")

if prompt := st.chat_input("메시지를 입력하세요..."):
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.spinner("답변 생성 중..."):
            # 방금 보낸 메시지까지 반영해서 정보를 먼저 추출한 뒤,
            # 갱신된 정보로 다음 질문을 만든다 (순서가 반대면 방금 답한 항목을 다시 물어봄)
            st.session_state.collected_info = extract_info_from_message(
                st.session_state.messages, st.session_state.collected_info
            )
            response = get_next_response(
                st.session_state.messages,
                st.session_state.collected_info
            )
        st.markdown(response)

    st.session_state.messages.append({"role": "assistant", "content": response})

    # AI가 완료 신호 보냈을 때 완료 처리
    if "정보 수집이 완료되었습니다" in response:
        st.session_state.info_complete = True

    st.rerun()