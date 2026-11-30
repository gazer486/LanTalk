"""LanTalk GUI / microphone list / headless LAN discovery."""
import argparse
import ipaddress
import json
import platform
import sys
import time


def ipv4(value):
    try:
        return str(ipaddress.IPv4Address(value))
    except ipaddress.AddressValueError as exc:
        raise argparse.ArgumentTypeError("로컬 IPv4 주소를 입력하세요") from exc


def duration(value):
    try:
        number = int(value)
        if not 1 <= number <= 3600:
            raise ValueError()
        return number
    except ValueError as exc:
        raise argparse.ArgumentTypeError("1~3600초를 입력하세요") from exc


def main():
    parser = argparse.ArgumentParser(description="LanTalk LAN 음성 통화 / 마이크 진단 / 상대방 검색")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--list-devices", action="store_true", help="입력 장치 목록 출력")
    modes.add_argument("--discover", action="store_true", help="GUI 없이 LAN 검색 후 JSON 출력")
    modes.add_argument("--check-aec", action="store_true", help="장치 없이 네이티브 AEC 로딩/처리 확인")
    parser.add_argument("--name", help="LAN에 표시할 이름 (기본: 컴퓨터 호스트 이름)")
    parser.add_argument("--interface", type=ipv4, default="0.0.0.0", help="Wi-Fi 로컬 IPv4 (기본: OS 선택)")
    parser.add_argument("--seconds", type=duration, default=6, help="CLI 검색 시간 (기본 6초)")
    args = parser.parse_args()
    print("Python {} / {} / {}".format(platform.python_version(), platform.system(), platform.machine()), file=sys.stderr)
    try:
        if args.check_aec:
            import numpy as np
            from lantalk.aec import EchoCanceller, RenderHistory
            engine = EchoCanceller(RenderHistory())
            result = engine.process(np.zeros(480, dtype=np.float32), 1.0)
            if len(result) != 960:
                raise RuntimeError("AEC 처리 결과 길이 오류")
            print("AEC 로딩/프레임 처리 OK (내부 8kHz 음성 대역, 실제 방 에코 효과는 별도 검증)")
        elif args.discover:
            from lantalk.discovery import Discovery
            service = Discovery(name=args.name, interface=args.interface)
            service.start()
            try:
                time.sleep(args.seconds)
                snapshot = service.snapshot()
                print(json.dumps(snapshot, ensure_ascii=False, indent=2))
                return 1 if snapshot["error"] else 0
            finally:
                service.close()
        elif args.list_devices:
            from lantalk.audio import Microphone
            devices = Microphone().devices()
            for index, info in devices:
                print("{}: {} / {} input channels / {} Hz".format(index, info["name"],
                      info["max_input_channels"], info["default_samplerate"]))
            if not devices:
                print("입력 장치가 없습니다.")
                return 1
        else:
            from lantalk.gui import run
            run(name=args.name, interface=args.interface)
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print("실행 실패: {}\nREADME.md의 의존성·권한·네트워크 설정을 확인하세요.".format(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
