from app.esi.client import EsiResponseError
from app.identity.resolver import BulkNameResolver, EntityRef


class MemoryRepository:
    def __init__(self, refs: list[EntityRef]) -> None:
        self.refs = refs
        self.names: dict[EntityRef, str] = {}
        self.bad: set[EntityRef] = set()
        self.commits = 0

    def pending(self, limit: int) -> list[EntityRef]:
        return self.refs[:limit]

    def resolved(self, ref: EntityRef, name: str) -> None:
        self.names[ref] = name

    def unresolvable(self, ref: EntityRef) -> None:
        self.bad.add(ref)

    def commit(self) -> None:
        self.commits += 1


class PoisonedBatchClient:
    def __init__(self, invalid_id: int) -> None:
        self.invalid_id = invalid_id
        self.calls: list[list[int]] = []

    def resolve_names(self, ids: list[int]) -> list[dict[str, object]]:
        self.calls.append(ids)
        if self.invalid_id in ids:
            raise EsiResponseError(404)
        return [
            {"category": "character", "id": entity_id, "name": f"Pilot {entity_id}"}
            for entity_id in ids
        ]


def test_poisoned_batch_binary_splits_and_does_not_block_valid_ids() -> None:
    refs = [EntityRef("character", entity_id) for entity_id in (101, 102, 103, 104)]
    repository = MemoryRepository(refs)
    client = PoisonedBatchClient(invalid_id=103)

    summary = BulkNameResolver(client, repository).resolve_pending()

    assert summary.resolved == 3
    assert summary.unresolvable == 1
    assert repository.bad == {EntityRef("character", 103)}
    assert set(repository.names) == set(refs) - repository.bad
    assert [101, 102, 103, 104] in client.calls
    assert [103] in client.calls


def test_successful_incomplete_response_is_terminal_not_an_endless_retry() -> None:
    ref = EntityRef("alliance", 9001)
    repository = MemoryRepository([ref])

    class EmptyClient:
        def resolve_names(self, ids: list[int]) -> list[dict[str, object]]:
            return []

    summary = BulkNameResolver(EmptyClient(), repository).resolve_pending()
    assert summary.unresolvable == 1
    assert repository.bad == {ref}
