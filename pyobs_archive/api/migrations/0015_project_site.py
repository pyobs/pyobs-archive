from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    """Projects per site. The primary key changes, so the table is made anew instead of converted:
    it is only a mirror, the next `manage.py sync_projects` fills it again. Until then, with
    PROJECT_ACCESS_CONTROL on, only superusers and staff see frames."""

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("api", "0014_frame_valid"),
    ]

    operations = [
        migrations.DeleteModel(name="Project"),
        migrations.CreateModel(
            name="Project",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("site", models.CharField(blank=True, default="", max_length=10, verbose_name="Site")),
                ("code", models.CharField(max_length=10, verbose_name="Project code")),
                ("name", models.CharField(max_length=200, verbose_name="Project name")),
                ("public", models.BooleanField(default=False, verbose_name="Visible to every authenticated user")),
                ("users", models.ManyToManyField(blank=True, related_name="projects", to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.AddConstraint(
            model_name="project",
            constraint=models.UniqueConstraint(fields=("site", "code"), name="project_site_code"),
        ),
    ]
