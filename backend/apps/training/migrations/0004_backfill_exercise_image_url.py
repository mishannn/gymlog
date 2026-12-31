from django.db import migrations


def backfill_image_url(apps, schema_editor):
    Exercise = apps.get_model("training", "Exercise")
    rows = (
        Exercise.objects.filter(image_url__isnull=True)
        .exclude(media_url__isnull=True)
        .only("id", "media_url", "image_url")
    )
    for exercise in rows.iterator(chunk_size=500):
        media_url = exercise.media_url or ""
        if "/videos/" in media_url and media_url.endswith(".gif"):
            exercise.image_url = media_url.replace("/videos/", "/images/")[:-4] + ".jpg"
            Exercise.objects.filter(pk=exercise.pk).update(image_url=exercise.image_url)


class Migration(migrations.Migration):
    dependencies = [
        ("training", "0003_exercise_image_url"),
    ]

    operations = [
        migrations.RunPython(backfill_image_url, migrations.RunPython.noop),
    ]
