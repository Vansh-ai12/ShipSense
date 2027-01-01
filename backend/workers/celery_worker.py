from workers.celery_app import app

if __name__ == "__main__":
    from celery.signals import worker_ready

    from services.worker_heartbeat import worker_heartbeat

    heartbeat = worker_heartbeat("celery-worker")
    started = False

    @worker_ready.connect
    def start_heartbeat(**_kwargs):
        global started
        heartbeat.__enter__()
        started = True

    try:
        app.worker_main(["worker", "--loglevel=INFO"])
    finally:
        if started:
            heartbeat.__exit__(None, None, None)
