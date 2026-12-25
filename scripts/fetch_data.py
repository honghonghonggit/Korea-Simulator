"""공개 통계 원본을 data/raw에 받는다. 이미 받은 파일은 건너뛴다.

정부 사이트는 연결이 자주 끊겨서 될 때까지 짧게 다시 시도한다. 전체 약 130MB.
"""
import http.client
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

RAW = Path(__file__).resolve().parent.parent / "data/raw"
KOSIS = "https://kosis.kr"
# 시군구 사이 이동 표(통계청 국내인구이동 마이크로데이터를 집계한 공개 저장소). 커밋을 고정한다.
OD = ("https://raw.githubusercontent.com/dongwoo2022008/korea-migration-network/"
      "20f7bc5594143adae8c1b7cbe87b275919e4b84c/data/od_matrix/migration_long.parquet")


def get(url, form=None):
    data = urllib.parse.urlencode(form).encode() if form else None
    for i in range(20):
        try:
            with urllib.request.urlopen(url, data, timeout=100) as r:
                body = r.read()
            if body:
                return body
        except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
            print("  다시 시도", i + 1, e)
        time.sleep(1)
    sys.exit(f"받지 못함: {url}")


def save(path, make):
    if path.exists() and path.stat().st_size:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    body = make()
    part = path.with_suffix(".part")
    part.write_bytes(body)
    part.replace(path)
    print(path.relative_to(RAW), len(body))


def population(year):
    """행정안전부 주민등록 인구: 전국 시군구, 남녀, 1세별. 2026년만 11월 말이고 나머지는 12월 말."""
    month = 11 if year == 2026 else 12
    return get("https://jumin.mois.go.kr/downloadCsvAge.do?searchYearMonth=month&xlsStats=2", {
        "sltOrgType": 1, "sltOrgLvl1": "A", "sltOrgLvl2": "", "gender": "gender", "sum": "sum", "sltUndefType": "",
        "searchYearStart": year, "searchMonthStart": month, "searchYearEnd": year, "searchMonthEnd": month,
        "sltOrderType": 1, "sltOrderValue": "ASC", "sltArgTypes": 1, "sltArgTypeA": 0, "sltArgTypeB": 100,
        "category": "month", "state": 2})


def kosis_files(table):
    """KOSIS 대용량 자료 목록에서 {파일 이름: 파일 번호}."""
    found = {}
    for page in range(1, 10):
        html = get(f"{KOSIS}/statisticsList/mass/mass_list.jsp", {"tbl_id": table, "org_id": 101, "currpage": page}).decode("utf-8", "replace")
        new = {name: no for no, name in re.findall(r'value="(\d+)/([^"]+)"', html)}
        if not new.keys() - found.keys():
            break
        found |= new
    return found


def kosis(table, files, name):
    form = {"tbl_id": table, "org_id": 101, "filename": name, "file_no": files[name], "file_type": "ONE", "page": "kosis"}
    seq = re.search(rb"setDownNo\('(\d+)", get(f"{KOSIS}/statisticsList/mass/mass_down_seq.jsp", form)).group(1).decode()
    return get(f"{KOSIS}/file_mass/file_down.jsp", form | {
        "vw_cd": "", "list_id": "", "usrId": "null", "usrName": "null", "down_cnt": 1, "use_no": seq})


def main():
    for y in range(2008, 2027):
        save(RAW / f"pop/{y}.csv", lambda: population(y))
    for folder, table, code, years in (("dth", "DT_1B80A18", "Y", range(2008, 2026)), ("mig", "DT_1B26001", "M", range(2015, 2026)),
                                       ("house", "DT_1JC1517", "Y", (2015, 2020, 2025))):
        need = [y for y in years if not (RAW / f"{folder}/{y}.zip").exists()]
        files = kosis_files(table) if need else {}
        for y in need:
            save(RAW / f"{folder}/{y}.zip", lambda: kosis(table, files, f"101_{table}_{code}_{y}"))
    save(RAW / "od.parquet", lambda: get(OD))


if __name__ == "__main__":
    main()
