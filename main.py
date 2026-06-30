import io
import json
import re
from dataclasses import dataclass
from typing import Any

import pandas as pd
import streamlit as st
from pypdf import PdfReader


REQUIRED_COLUMNS = ["번호", "성명", "학년", "세부능력 및 특기사항"]

COLUMN_ALIASES = {
    "번호": ["번호", "학번", "순번", "No", "NO"],
    "성명": ["성명", "이름", "학생명", "학생 성명"],
    "학년": ["학년", "학년명"],
    "세부능력 및 특기사항": [
        "세부능력 및 특기사항",
        "세부능력및특기사항",
        "세특",
        "과목별 세부능력 및 특기사항",
        "과목별세부능력및특기사항",
    ],
}

DEFAULT_RULES: dict[str, dict[str, Any]] = {
    "2024": {
        "max_chars": 1500,
        "max_bytes": 4500,
        "caution_words": [
            "최고", "완벽", "천재", "영재", "전교", "등수", "1등", "꼴찌",
            "부모", "아버지", "어머니", "엄마", "아빠", "가정형편", "경제적",
            "종교", "정치", "장애", "질병", "우울",
        ],
        "replace_map": {"최고": "뛰어난", "완벽": "충실", "천재": "높은 이해도를 보이는 학생", "꼴찌": "학습 보완이 필요한"},
    },
    "2025": {
        "max_chars": 1500,
        "max_bytes": 4500,
        "caution_words": [
            "최고", "완벽", "천재", "영재", "전교", "등수", "1등", "꼴찌",
            "부모", "아버지", "어머니", "엄마", "아빠", "가정형편", "경제적",
            "종교", "정치", "장애", "질병", "우울", "진단", "상담",
        ],
        "replace_map": {"최고": "우수한", "완벽": "안정적인", "천재": "빠른 이해를 보이는 학생", "진단": "관찰"},
    },
    "2026": {
        "max_chars": 1500,
        "max_bytes": 4500,
        "caution_words": [
            "최고", "완벽", "천재", "영재", "전교", "등수", "1등", "꼴찌",
            "부모", "아버지", "어머니", "엄마", "아빠", "가정형편", "경제적",
            "종교", "정치", "장애", "질병", "우울", "진단", "상담", "치료",
        ],
        "replace_map": {"최고": "돋보이는", "완벽": "완성도 높은", "천재": "깊이 있게 이해하는 학생", "치료": "지원"},
    },
}

PDF_CAUTION_CANDIDATES = [
    "최고", "완벽", "천재", "영재", "전교", "등수", "1등", "꼴찌", "서열",
    "부모", "아버지", "어머니", "엄마", "아빠", "가정형편", "경제적",
    "종교", "정치", "정당", "장애", "질병", "진단", "치료", "상담", "우울",
    "개인정보", "주민등록번호", "전화번호", "주소", "논문", "소논문", "외부대회",
    "교외상", "공인어학", "인증시험", "봉사시간", "사교육", "학원",
]


@dataclass
class CheckResult:
    status: str
    severity: str
    messages: list[str]
    suggestion: str
    char_count: int
    byte_count: int


def normalize_column_name(value: Any) -> str:
    return re.sub(r"\s+", "", str(value).strip()).lower()


def build_column_mapping(columns: list[str]) -> dict[str, str]:
    normalized_columns = {normalize_column_name(col): col for col in columns}
    mapping = {}
    for required, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            found = normalized_columns.get(normalize_column_name(alias))
            if found:
                mapping[required] = found
                break
    return mapping


def extract_pdf_text(uploaded_pdf: Any) -> tuple[str, int]:
    reader = PdfReader(io.BytesIO(uploaded_pdf.getvalue()))
    page_texts = []
    for page in reader.pages:
        page_texts.append(page.extract_text() or "")
    return "\n".join(page_texts), len(reader.pages)


def find_rule_number(pdf_text: str, label_patterns: list[str], unit_pattern: str, default_value: int) -> int:
    normalized = re.sub(r"\s+", " ", pdf_text)
    candidates: list[int] = []
    for label in label_patterns:
        pattern = rf"{label}.{{0,120}}?(\d{{3,5}})\s*{unit_pattern}"
        candidates.extend(int(match) for match in re.findall(pattern, normalized))
    if not candidates:
        return default_value
    sensible = [value for value in candidates if 100 <= value <= 9000]
    return sensible[0] if sensible else default_value


def derive_rules_from_pdf(base_rules: dict[str, Any], pdf_text: str) -> dict[str, Any]:
    rules = base_rules.copy()
    rules["max_chars"] = find_rule_number(
        pdf_text,
        ["세부능력.?및.?특기사항", "세특", "과목별.?세부능력"],
        "자",
        int(base_rules.get("max_chars", 1500)),
    )
    rules["max_bytes"] = find_rule_number(
        pdf_text,
        ["세부능력.?및.?특기사항", "세특", "과목별.?세부능력"],
        "(?:byte|바이트)",
        int(base_rules.get("max_bytes", 4500)),
    )

    base_words = [str(word).strip() for word in base_rules.get("caution_words", []) if str(word).strip()]
    pdf_words = [word for word in PDF_CAUTION_CANDIDATES if word in pdf_text]
    rules["caution_words"] = sorted(set(base_words + pdf_words), key=lambda word: (len(word), word))
    rules["_pdf_detected_words"] = pdf_words
    return rules


def load_rule_profile(year: str, uploaded_pdf: Any) -> tuple[dict[str, Any], str, int]:
    rules = DEFAULT_RULES.get(year, DEFAULT_RULES["2026"]).copy()
    if uploaded_pdf is None:
        return rules, "", 0
    try:
        pdf_text, page_count = extract_pdf_text(uploaded_pdf)
    except Exception as exc:
        st.warning(f"PDF 파일을 읽지 못했습니다. 기본 규칙을 사용합니다. ({exc})")
        return rules, "", 0
    if not pdf_text.strip():
        st.warning("PDF에서 텍스트를 추출하지 못했습니다. 스캔 이미지 PDF라면 OCR 처리가 필요합니다.")
        return rules, "", page_count
    return derive_rules_from_pdf(rules, pdf_text), pdf_text, page_count


def clean_text(text: Any) -> str:
    if pd.isna(text):
        return ""
    text = str(text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([,.!?])", r"\1", text)
    return text.strip()


def apply_replacements(text: str, replace_map: dict[str, str]) -> str:
    suggestion = text
    for source, target in replace_map.items():
        suggestion = suggestion.replace(source, target)
    return suggestion


def check_record(row: pd.Series, rules: dict[str, Any], text_column: str, name_column: str) -> CheckResult:
    original_text = "" if pd.isna(row[text_column]) else str(row[text_column])
    text = clean_text(original_text)
    student_name = "" if pd.isna(row[name_column]) else str(row[name_column]).strip()
    messages: list[str] = []
    severity = "정상"

    char_count = len(text)
    byte_count = len(text.encode("utf-8"))
    max_chars = int(rules.get("max_chars", 1500))
    max_bytes = int(rules.get("max_bytes", 4500))
    caution_words = [str(word).strip() for word in rules.get("caution_words", []) if str(word).strip()]
    replace_map = {str(k): str(v) for k, v in rules.get("replace_map", {}).items()}

    if not text:
        messages.append("세부능력 및 특기사항이 비어 있습니다.")
        severity = "높음"
    if char_count > max_chars:
        messages.append(f"글자 수가 기준({max_chars}자)을 초과했습니다.")
        severity = "높음"
    if byte_count > max_bytes:
        messages.append(f"UTF-8 바이트 수가 기준({max_bytes}byte)을 초과했습니다.")
        severity = "높음"

    found_words = [word for word in caution_words if word in text]
    if found_words:
        messages.append("주의 표현 확인 필요: " + ", ".join(found_words))
        if severity != "높음":
            severity = "중간"

    if student_name and student_name in text:
        messages.append("본문에 학생 성명이 포함되어 있습니다. 필요 여부를 확인하세요.")
        if severity == "정상":
            severity = "낮음"

    if re.search(r"\d{2,3}-\d{3,4}-\d{4}", text):
        messages.append("전화번호로 보이는 개인정보가 포함되어 있습니다.")
        severity = "높음"
    if re.search(r"\d{6}-\d{7}", text):
        messages.append("주민등록번호 형태의 개인정보가 포함되어 있습니다.")
        severity = "높음"
    if "\n" in original_text or "\r" in original_text:
        messages.append("줄바꿈이 포함되어 있습니다. 입력 형식에 맞게 한 문단으로 정리하세요.")
        if severity == "정상":
            severity = "낮음"

    suggestion = apply_replacements(text, replace_map)
    status = "통과" if not messages else "검토 필요"
    return CheckResult(status, severity, messages, suggestion, char_count, byte_count)


def make_result_workbook(df: pd.DataFrame) -> bytes:
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="점검결과")
        worksheet = writer.sheets["점검결과"]
        for column_cells in worksheet.columns:
            max_length = max(len(str(cell.value or "")) for cell in column_cells)
            worksheet.column_dimensions[column_cells[0].column_letter].width = min(max(max_length + 2, 10), 60)
    return output.getvalue()


def main() -> None:
    st.set_page_config(page_title="생기부 세특 점검", page_icon="✓", layout="wide")
    st.title("생기부 세특 점검")
    st.caption("엑셀 파일의 번호, 성명, 학년, 세부능력 및 특기사항을 읽어 연도별 규칙으로 점검하고 수정 제안을 만듭니다.")

    with st.sidebar:
        st.header("점검 기준")
        year = st.selectbox("적용 연도", sorted(DEFAULT_RULES.keys(), reverse=True))
        uploaded_rule_pdf = st.file_uploader("기재요령 PDF", type=["pdf"])
        rules, pdf_text, page_count = load_rule_profile(year, uploaded_rule_pdf)

        if uploaded_rule_pdf is not None:
            st.success(f"PDF {page_count}쪽을 읽었습니다.")
            detected_words = rules.get("_pdf_detected_words", [])
            if detected_words:
                st.caption("PDF에서 확인한 주의 표현: " + ", ".join(detected_words[:12]))
            with st.expander("PDF 추출 텍스트 미리보기"):
                st.text_area("추출 텍스트", value=pdf_text[:4000], height=220, disabled=True)

        max_chars = st.number_input("최대 글자 수", min_value=100, max_value=3000, value=int(rules["max_chars"]))
        max_bytes = st.number_input("최대 바이트 수", min_value=300, max_value=9000, value=int(rules["max_bytes"]))
        caution_text = st.text_area("주의 표현", value=", ".join(rules.get("caution_words", [])), height=140)
        rules["max_chars"] = max_chars
        rules["max_bytes"] = max_bytes
        rules["caution_words"] = [word.strip() for word in caution_text.split(",") if word.strip()]

    uploaded_file = st.file_uploader("점검할 엑셀 파일 업로드", type=["xlsx", "xls"])
    if uploaded_file is None:
        st.info("엑셀 파일을 올리면 점검 결과가 이곳에 표시됩니다.")
        with st.expander("PDF 규칙 적용 방식"):
            st.write("학교생활기록부 기재요령 PDF를 사이드바에 올리면 텍스트를 추출해 세특 관련 글자 수, 바이트 수, 주의 표현 후보를 점검 기준에 반영합니다.")
            st.write("스캔본처럼 글자가 이미지로만 들어 있는 PDF는 먼저 OCR 처리한 뒤 업로드해야 합니다.")
        return

    try:
        df = pd.read_excel(uploaded_file)
    except Exception as exc:
        st.error(f"엑셀 파일을 읽지 못했습니다. 파일 형식을 확인해 주세요. ({exc})")
        return

    if df.empty:
        st.warning("업로드한 엑셀 파일에 데이터가 없습니다.")
        return

    column_mapping = build_column_mapping(list(df.columns))
    missing_columns = [col for col in REQUIRED_COLUMNS if col not in column_mapping]
    if missing_columns:
        st.error("필수 열을 찾지 못했습니다: " + ", ".join(missing_columns))
        st.write("현재 파일의 열:", ", ".join(map(str, df.columns)))
        return

    text_column = column_mapping["세부능력 및 특기사항"]
    name_column = column_mapping["성명"]
    checked_rows = []
    for _, row in df.iterrows():
        result = check_record(row, rules, text_column, name_column)
        checked_rows.append({
            "점검상태": result.status,
            "위험도": result.severity,
            "점검결과": "\n".join(result.messages) if result.messages else "특이사항 없음",
            "수정제안": result.suggestion,
            "글자수": result.char_count,
            "바이트수": result.byte_count,
        })

    result_df = pd.concat([df.reset_index(drop=True), pd.DataFrame(checked_rows)], axis=1)
    total_count = len(result_df)
    needs_review = int((result_df["점검상태"] == "검토 필요").sum())
    high_risk = int((result_df["위험도"] == "높음").sum())

    metric_cols = st.columns(3)
    metric_cols[0].metric("전체", f"{total_count:,}건")
    metric_cols[1].metric("검토 필요", f"{needs_review:,}건")
    metric_cols[2].metric("높은 위험도", f"{high_risk:,}건")

    filter_value = st.radio("보기", ["전체", "검토 필요", "통과"], horizontal=True)
    visible_df = result_df if filter_value == "전체" else result_df[result_df["점검상태"] == filter_value]
    st.dataframe(visible_df, use_container_width=True, hide_index=True)

    excel_bytes = make_result_workbook(result_df)
    st.download_button(
        "점검 결과 엑셀 다운로드",
        data=excel_bytes,
        file_name=f"생기부_세특_점검결과_{year}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary",
    )


if __name__ == "__main__":
    main()
