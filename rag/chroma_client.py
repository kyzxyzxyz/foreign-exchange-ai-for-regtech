"""ChromaDB 클라이언트를 경로마다 하나만 만들어 함께 쓴다.

서버가 막 켜진 뒤 요청 여러 개가 동시에 ``chromadb.PersistentClient``를 처음 만들면
ChromaDB 내부 초기화가 겹쳐 "Could not connect to tenant default_tenant" 오류가 난다
(운영 서버에서 배포 직후 동시 요청 일부가 500으로 실패). 잠금을 걸고 한 번만 만든다.
"""

from __future__ import annotations

import threading

import chromadb

_clients: dict[str, object] = {}
_lock = threading.Lock()


def get_chroma_client(path: str):
    with _lock:
        client = _clients.get(path)
        if client is None:
            client = chromadb.PersistentClient(path=path)
            _clients[path] = client
        return client
