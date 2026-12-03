"""Convert legacy geography columns in place before exporting from a PostGIS host."""


def convert(schema_editor, table, columns):
    conn = schema_editor.connection
    if conn.vendor != "postgresql":
        return
    quote = schema_editor.quote_name
    with conn.cursor() as cursor:
        for column in columns:
            cursor.execute("""
                SELECT t.typname FROM pg_attribute a JOIN pg_type t ON t.oid = a.atttypid
                WHERE a.attrelid = %s::regclass AND a.attname = %s AND NOT a.attisdropped
            """, [table, column])
            kind, = cursor.fetchone()
            if kind == "jsonb":
                continue
            if kind not in {"geometry", "geography"}:
                raise ValueError(f"Unexpected type for {table}.{column}: {kind}")
            cursor.execute("""
                SELECT i.relname FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid
                JOIN pg_am am ON am.oid = i.relam
                JOIN pg_attribute a ON a.attrelid = x.indrelid AND a.attnum = x.indkey[0]
                WHERE x.indrelid = %s::regclass AND a.attname = %s
                  AND x.indnatts = 1 AND am.amname = 'gist'
            """, [table, column])
            for index, in cursor.fetchall():
                cursor.execute(f"DROP INDEX {quote(index)}")
            col = quote(column)
            cursor.execute(f"ALTER TABLE {quote(table)} ALTER COLUMN {col} TYPE jsonb "
                           f"USING (ST_AsGeoJSON({col}::geometry, 17)::jsonb -> 'coordinates')")
