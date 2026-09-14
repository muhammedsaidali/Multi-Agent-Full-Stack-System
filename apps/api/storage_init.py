"""Initialize deployment-owned object-storage resources."""

from packages.config import load_object_storage_settings
from packages.storage import create_minio_storage


def main() -> None:
    """Create the configured bucket before API and worker startup."""

    storage = create_minio_storage(load_object_storage_settings())
    storage.ensure_bucket()


if __name__ == "__main__":
    main()
