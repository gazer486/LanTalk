# LanTalk — LAN 음성 통화

Catalina Intel iMac과 Sequoia Apple Silicon Mac mini를 위한 Python/Tkinter 앱입니다. LAN 자동 검색, 통화 요청·수락·거절·종료, 양방향 UDP 음성 송수신, 출력 장치 선택, 음소거, 수신 음량과 상시 양방향 통화를 제공합니다. 누르고 말하기 버튼과 스피커 모드 전환은 제거했습니다. 파일 녹음과 외부 서버 전송은 하지 않습니다.

> 신뢰하는 사설 LAN 전용입니다. 통화/검색은 암호화되지 않으며 상대 이름은 인증된 신원이 아닙니다. Speex 기반 AEC를 기본 활성화했습니다. 효과는 방/장치/음량에 따라 다르며 완전 제거를 보장하지 않습니다. AEC 내부는 8kHz 전화 음성 대역으로 처리합니다. 먼저 낮은 음량으로 테스트하세요.

## 저장소 및 개발 내역

- GitHub: https://github.com/gazer486/LanTalk
- [개발 정리](docs/development-summary.md): 단계별 구현, 구조, 검증 결과와 남은 제한
- [AEC 검증 결과](docs/verification-aec.md): 실제 테스트 수치와 실기기 검증 범위

```sh
git clone https://github.com/gazer486/LanTalk.git
cd LanTalk
```

최초 설치는 아래 절차를 따르세요. 가상환경과 이전 배포 ZIP/로그는 저장소에 포함하지 않습니다.

## 업데이트와 실행

두 Mac 모두 최신 버전으로 업데이트해야 합니다. 이전 검색 전용 버전은 목록에 보이지만 `구버전/검색 전용`으로 표시되어 통화 요청할 수 없습니다. AEC용 `pyaec==1.0.1`이 추가되었습니다. 기존 가상환경에서 반드시 `python -m pip install -r requirements.txt`를 실행하세요. 기존 각 Mac의 가상환경을 사용할 수 있으며, Linux `.venv`는 복사하지 마세요.

```sh
cd /실제로/복사한/LanTalk
source .venv/bin/activate
python -m pip install -r requirements.txt
python main.py --check-aec
# iMac
python main.py --name "iMac-2013"
# Mac mini에서는 아래 명령 사용
python main.py --name "Mac-mini-M4"
```

## 처음 설치하는 경우

Python 3.9~3.12 문법/의존성을 대상으로 하며 Python 3.11을 권장합니다. 3.13 이상은 NumPy<2 요구사항과 호환되지 않을 수 있습니다. OS별 실제 설치 조합을 모두 검증한 것은 아닙니다.

```sh
python3 --version
python3 -m tkinter
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python main.py
```

여러 Python 버전이 있다면 가상환경 생성에 `python3.11 -m venv .venv`를 사용하세요. Tkinter는 pip 설치 대상이 아닙니다. `python3 -m tkinter`가 실패하면 해당 Python 배포판의 Tcl/Tk 지원을 확인하세요. macOS sounddevice wheel은 일반적으로 PortAudio를 포함하지만, OS/Python/CPU 아키텍처에 맞는 설치가 필요합니다.

## 통화 방법

1. 위쪽 첫 목록에서 마이크, 두 번째 목록에서 출력 장치를 선택합니다. `OS 기본 출력`도 가능합니다.
2. 상대 목록에서 컴퓨터를 선택하고 `선택 상대에게 통화 요청`을 누릅니다.
3. 상대방은 이름/IP를 확인하고 `수락`을 누릅니다. 수락 전에는 통화용 마이크를 열거나 음성을 보내지 않습니다.
4. 연결되면 전화처럼 바로 말하고 들으세요. 별도 버튼, 모드 선택, 창 포커스 유지가 필요하지 않습니다. 음소거하지 않는 한 통화가 끝날 때까지 양방향 음성이 계속 전달됩니다.
5. `마이크 음소거`, `수신 음량`으로 조절하고 `거절 / 취소 / 종료`로 끝냅니다.

마이크 음소거는 내 목소리 전송만 막으며 상대 소리는 계속 들립니다. 양쪽 모두 이 상시 통화 버전으로 업데이트하세요. 이전 버전을 그대로 사용하면 그쪽은 기존 누르고 말하기 방식으로 동작할 수 있습니다.

마이크 진단 `시작`은 통화 전에 반드시 누를 필요가 없습니다. 진단 중 통화를 시작/수락하면 진단 스트림을 닫고 통화 스트림으로 전환합니다. 통화 상태의 송신/수신 패킷 수가 증가하는지 확인하세요. 위쪽 레벨/샘플 표시는 별도 진단 기능입니다.

`에코 제거(AEC)` 체크는 기본으로 켜져 있습니다. 추가 참조 지연은 0ms에서 시작하세요. 통화 상태에 `AEC 활성`이 나오는지 확인합니다. 체크 해제는 이어폰 사용 시 비교 진단용이며 상시 통화 방식은 바뀌지 않습니다. 통화 도중 장치/AEC 설정을 바꾸려면 통화를 종료하고 다시 요청하세요. 처음에는 스피커와 앱 수신 음량을 낮게 설정하세요.

## 연결 문제

- 두 Mac에서 마이크와 LAN 검색은 사용자 확인 완료입니다. 이번 통화 기능의 실제 음질/지연/권한 동작은 추가 확인이 필요합니다.
- 검색만 되고 통화가 안 되면 실행 Python/앱의 TCP·UDP 수신 연결과 로컬 네트워크 권한을 확인하세요. 검색 UDP 45454 외에 통화용 동적 TCP/UDP 포트를 사용합니다.
- 통화는 48,000 Hz / mono 입력·출력이 가능한 장치가 필요합니다. 지원하지 않는 장치는 명시적으로 오류 처리하며 자동 리샘플링은 하지 않습니다.
- VPN/다중 네트워크 환경에서는 `--interface <이 Mac의 Wi-Fi IPv4>`를 지정하세요.
- 소리가 전달되지 않으면 `마이크 음소거` 상태와 입력 장치, 출력 음량을 확인하세요. 상시 통화는 별도 말하기 버튼을 요구하지 않습니다.
- 음성만 일시적으로 끊겨도 TCP 제어가 살아 있으면 통화를 유지하고 복구를 기다립니다. TCP와 음성 모두 30초 이상 응답이 없거나 실제 연결 종료/치명적 오류가 확인되면 통화를 종료합니다. 이미 종료된 TCP 연결을 자동으로 재접속하는 기능은 아닙니다.
- macOS 진단 로그: `~/Library/Logs/LanTalk/lantalk.log`. 음성은 저장하지 않으며 상태, 카운터, 오류 사유만 기록합니다. 다시 끊기면 두 Mac의 로그와 발생 시각을 확인하세요.

AEC 설정/끊김 진단: `docs/aec-and-stability.md`
상세 실기기 검증: `docs/voice-call.md`
검색 문제 해결: `docs/lan-discovery.md`
마이크 권한/장치 진단: `docs/microphone-test.md`

## CLI 진단

```sh
python main.py --list-devices
python main.py --discover --seconds 8 --name "검색진단"
```

CLI 검색은 통화 기능을 열지 않으므로 상대 목록에 `구버전/검색 전용`으로 표시됩니다.

## 개발 검증

```sh
python -m unittest discover -s tests -v
python -m compileall -q main.py lantalk tests
PYTHONPATH=. python tests/discovery_integration.py
PYTHONPATH=.:tests python tests/gui_smoke.py
PYTHONPATH=.:tests python tests/call_gui_smoke.py
PYTHONPATH=.:tests python tests/call_soak.py
```

실제 TCP/UDP와 Tk GUI로 통화 흐름을 테스트하지만, Linux 오디오 backend는 합성 샘플을 생성하는 테스트용입니다. 테스트 통과는 두 Mac 실음성, 지연, 에코 제거, 장시간 통화 품질을 보장하지 않습니다. AEC는 실제 네이티브 라이브러리와 합성 에코로 검증합니다. macOS 실음향 효과는 아직 미검증이며 암호화/상대 인증, 인터넷 NAT 통과, 다자 통화는 구현하지 않았습니다.
