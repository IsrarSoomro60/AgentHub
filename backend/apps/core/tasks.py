from celery import shared_task


@shared_task(name="core.purge_old_data")
def purge_old_data_task():
    from .retention import purge_old_data

    return purge_old_data()
