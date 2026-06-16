from backend.data.base_collector import BaseCollector
from backend.data.manifest import CollectionManifestRecord


DART_DISCLOSURE_ALLOWLIST = frozenset(
    {
        "source",
        "announcement_id",
        "version",
        "symbol",
        "disclosure_type",
        "title",
        "announcement_at",
        "known_at",
    }
)


class DartCollector(BaseCollector):
    def __init__(self, **kwargs):
        super().__init__(
            collector_name="dart_collector",
            collector_version="p2-03",
            **kwargs,
        )

    @staticmethod
    def zero_rows_are_success(manifest: CollectionManifestRecord) -> bool:
        return manifest.zero_rows_are_proven_complete
