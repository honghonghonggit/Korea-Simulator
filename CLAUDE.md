# Korea-Simulator 작업 규칙

작업 전에 docs/DESIGN.md를 먼저 읽는다. 결정이 바뀌면 해당 절을 고친다.

- 한국어로 답한다. 요청한 범위만 하고 수정은 최소로 한다.
- main에서 바로 작업한다. 커밋에 Claude를 공동 작성자로 남기지 않는다. 실명을 넣지 않는다.
- "최초"라고 쓰지 않는다. 실존 인물이 아니라 통계에 맞춘 가상의 사람임을 밝힌다.
- 받지 못한 자료를 임의 값으로 채우지 않는다. 가짜 인구는 tests/에서만 쓴다.
- 비교 실험은 모든 방법에 같은 자료와 기준 연도를 쓴다. 기준 연도 뒤의 자료가 예측에 들어가면 안 된다.
- README의 점수는 scripts/build_readme.py가 results/에서 만든다. results/sealed의 파일은 고치지 않는다.
- 화면 글자를 새로 쓰면 web/fonts/Pretendard.woff2에 그 글자가 있는지 확인한다(쓰는 글자만 넣은 글꼴이다).
- core/sim.c를 바꾸면 sim/expected.py도 맞추고 python -m pytest를 돌린다.
