"""측정 계층.

ProbeSet 공통 인터페이스:
    start(out_queue)  측정 시작. PingResult / SlowSample / TrafficSample 을 out_queue 에 넣는다.
    stop()
    network_info() -> NetworkInfo
"""
