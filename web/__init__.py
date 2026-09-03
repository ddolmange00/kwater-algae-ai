# -*- coding: utf-8 -*-
"""web — 녹조누리. 화면 한 겹.

greenalgae 을 **대체하지 않는다.** 굽기·판정·눈금·경보는 전부 greenalgae 것을 그대로 부르고,
web 가 갖는 것은 화면(`app/`)과 그 화면이 먹을 페이로드를 조립하는 얇은 층뿐이다.

    greenalgae/grade.py      눈금 · 색 · 기준선      ← web 가 import 한다 (복사하지 않는다)
    greenalgae/methods.py    판정 레지스트리          ← import
    greenalgae/alert/rules   경보 규칙                ← import
    greenalgae/ops/store     인력·장비·지시           ← import
    greenalgae/data/<판정>/  색인 · 경보 · 현장자료   ← 같은 폴더를 읽는다

그래서 `web/` 를 통째로 지워도 greenalgae 은 그대로 돈다. 반대로 greenalgae 의 눈금을 고치면
web 화면도 같이 바뀐다 — 두 화면이 서로 다른 자를 쓰는 일이 없다.

    python web/serve.py     녹조누리    :8014   (현장 · 산출 · 모델(라벨링·학습·진단 뷰어) · 설정)

2026-08-26 — 서버가 하나가 됐다. 라벨링(:8765) · 학습(:8770) · 진단 뷰어(:8011)의 화면
폴더와 HTTP 껍데기는 물러났고, 라우팅만 각 모듈의 dispatch() 로 남아 이 서버가
/api/label|train|viewer/… 로 넘긴다. 화면은 web/app 한 페이지 (레일 + 사이드바).

옛 대응 화면(`greenalgae/serve.py` :8012)은 2026-08-25 에 archive/greenalgae-service-screen/ 으로
물러났다 — 두 화면이 같은 자료를 다르게 보여 주면 상황실이 어느 쪽을 믿을지 정할 수 없다.
"""
