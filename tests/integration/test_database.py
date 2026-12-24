import asyncpg


async def test_connects_to_postgresql_18(database_url):
    connection = await asyncpg.connect(database_url, timeout=5)
    try:
        assert connection.get_server_version().major == 18
        assert (await connection.fetchval("select current_database()")).startswith("ndr_test_")
    finally:
        await connection.close()
