"""ChromaDB 클라이언트를 동시에 처음 만들어도 실패하지 않는다(rag/chroma_client.py).

배포 직후 동시 요청이 각자 ``chromadb.PersistentClient``를 만들다가
"Could not connect to tenant default_tenant" 오류로 500이 난 일이 있었다.
"""

from __future__ import annotations

import threading

from rag.chroma_client import get_chroma_client


def test_concurrent_first_use_shares_one_client(tmp_path):
    for trial in range(5):
        path = str(tmp_path / f"chroma_{trial}")
        clients, errors = [], []

        def use():
            try:
                client = get_chroma_client(path)
                client.get_or_create_collection("race_check")
                clients.append(client)
            except Exception as exc:  # noqa: BLE001 - 어떤 오류든 실패로 센다
                errors.append(exc)

        threads = [threading.Thread(target=use) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert errors == []
        assert len(clients) == 4 and all(client is clients[0] for client in clients)
