from workers.celery_app import app

if __name__ == "__main__":
    from services.worker_heartbeat import worker_heartbeat

    with worker_heartbeat("celery-beat"):
        app.start(["beat", "--loglevel=INFO"])
