"""«Kартридж» з латинською K → «Картридж» у назвах, описах і SEO-полях каталогу.

Пошук Google і пошук сайту вважають такі слова різними. Адреси не змінюються:
slugify дає «kartrydzh» для обох варіантів. Назви в оформлених замовленнях не чіпаємо.
"""
from alembic import op

revision = "b3d8f0a5c214"
down_revision = "a7e2c4d91b56"
branch_labels = None
depends_on = None

FIELDS = {"products": ("name", "name_lower", "description", "seo_title", "seo_description", "image_alt"),
          "categories": ("name", "description", "seo_title", "seo_description"),
          "subcategories": ("name", "description", "seo_title", "seo_description")}
# Перша літера в лівих частинах — латинська.
FIXES = (("K\u0430ртридж", "Картридж"), ("k\u0430ртридж", "картридж"))


def upgrade():
    for table, fields in FIELDS.items():
        for wrong, right in FIXES:
            changes = [f"{field} = REPLACE({field}, '{wrong}', '{right}')" for field in fields]
            if table == "products":
                changes.append("updated_at = CURRENT_TIMESTAMP")  # lastmod у sitemap
            where = " OR ".join(f"{field} LIKE '%{wrong}%'" for field in fields)
            op.execute(f"UPDATE {table} SET {', '.join(changes)} WHERE {where}")


def downgrade():
    pass  # Виправлену одруківку не повертаємо.
