#!/usr/bin/env python3
"""
Convert Oracle SQL test data files to PostgreSQL syntax.

Usage:
    py convert_postgres.py <oracle_dir>

    Reads all *.sql files from <oracle_dir>, converts Oracle syntax to
    PostgreSQL, and writes output to a 'postgres' sibling directory
    (created automatically if it doesn't exist).

Example:
    py convert_postgres.py activityuapmt/oracle
"""
import re
import os
import sys
import glob


def number_type_str(p_str):
    p = int(p_str)
    if p <= 4:
        return 'SMALLINT'
    elif p <= 9:
        return 'INTEGER'
    else:
        return 'BIGINT'


def convert_types(line):
    # VARCHAR2(n) -> CHARACTER VARYING(n)
    line = re.sub(r'(?i)VARCHAR2\((\d+)\)', r'CHARACTER VARYING(\1)', line)

    # NUMBER(p,s) -> NUMERIC(p,s), NUMBER(p) -> BIGINT/INTEGER/SMALLINT
    def number_sub(m):
        p_str = m.group(1)
        s_part = m.group(2)
        if s_part:
            s = s_part.lstrip(',').strip()
            return f'NUMERIC({p_str}, {s})'
        else:
            return number_type_str(p_str)

    line = re.sub(r'(?i)NUMBER\((\d+)(,\s*\d+)?\)', number_sub, line)

    # TIMESTAMP(6) -> TIMESTAMP(6) WITHOUT TIME ZONE
    line = re.sub(r'(?i)TIMESTAMP\(6\)(?!\s+WITHOUT)', 'TIMESTAMP(6) WITHOUT TIME ZONE', line)

    return line


def convert_date_if_datetime(line):
    """If a column definition has _DT_TM in the name, convert DATE -> TIMESTAMP(6) WITHOUT TIME ZONE."""
    # rstrip() removes trailing whitespace but preserves the comma
    m = re.match(r'^(\s+)([A-Za-z_]\w*)(\s+)DATE\s*(,?)$', line.rstrip())
    if m:
        col_name = m.group(2)
        comma = m.group(4)
        if re.search(r'_DT_TM', col_name, re.IGNORECASE):
            return f'{m.group(1)}{col_name}{m.group(3)}TIMESTAMP(6) WITHOUT TIME ZONE{comma}'
    return line


def lowercase_col_name(line):
    """Lowercase the first identifier (column name) on a CREATE TABLE body line."""
    return re.sub(r'^(\s+)([A-Z][A-Z0-9_]+)', lambda m: m.group(1) + m.group(2).lower(), line)


def is_constraint_line(stripped):
    """Return True if line is a constraint definition that should be removed."""
    return bool(re.match(r'(?i)(constraint\s|primary\s+key|references\s|check\s*\(|on\s+delete)', stripped))


def process_insert_line(line):
    """Lowercase column names in INSERT INTO ... (COL1, COL2, ...) VALUES."""
    def lower_col_list(m):
        before = m.group(1)
        cols = m.group(2)
        after = m.group(3)
        cols_lower = re.sub(r'[A-Z][A-Z0-9_]*', lambda cm: cm.group(0).lower(), cols)
        return f'{before}({cols_lower}){after}'

    line = re.sub(
        r'(INSERT\s+INTO\s+\w+\s*)\(([^)]+)\)(\s+VALUES)',
        lower_col_list, line, flags=re.IGNORECASE
    )
    return line


def convert_file(content):
    lines = content.split('\n')
    output = []
    state = 'before_create'
    ddl_body_lines = []
    table_name = None

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if state == 'before_create':
            if re.match(r'(?i)create\s+table\s+', stripped):
                m = re.match(r'(?i)create\s+table\s+(\w+)', stripped)
                table_name = m.group(1)
                state = 'in_create_header'
            elif stripped:
                output.append(line)
            i += 1

        elif state == 'in_create_header':
            if stripped == '(':
                output.append(f'CREATE TABLE {table_name}')
                output.append('(')
                state = 'in_create_body'
            i += 1

        elif state == 'in_create_body':
            if stripped == ')':
                # Process accumulated CREATE TABLE body lines
                col_lines = []
                skip_paren_depth = 0  # Track multi-line constraint continuations
                for body_line in ddl_body_lines:
                    body_stripped = body_line.strip()
                    if not body_stripped:
                        continue
                    # If we're inside a multi-line constraint block, skip until parens close
                    if skip_paren_depth > 0:
                        skip_paren_depth += body_stripped.count('(') - body_stripped.count(')')
                        if skip_paren_depth < 0:
                            skip_paren_depth = 0
                        continue
                    if is_constraint_line(body_stripped):
                        # Track unclosed parens for multi-line constraint bodies
                        depth = body_stripped.count('(') - body_stripped.count(')')
                        if depth > 0:
                            skip_paren_depth = depth
                        continue
                    # Remove NOT NULL
                    body_line = re.sub(r'(?i)\s+not\s+null', '', body_line)
                    # Convert DATE for _DT_TM columns first
                    body_line = convert_date_if_datetime(body_line)
                    # Convert Oracle types to PostgreSQL
                    body_line = convert_types(body_line)
                    # Lowercase column name (first identifier)
                    body_line = lowercase_col_name(body_line)
                    # Ensure trailing comma (will strip from last entry)
                    stripped_new = body_line.rstrip()
                    if stripped_new and not stripped_new.endswith(','):
                        body_line = stripped_new + ','
                    else:
                        body_line = stripped_new
                    col_lines.append(body_line)

                # Remove trailing comma from last column definition
                if col_lines:
                    col_lines[-1] = col_lines[-1].rstrip(',')

                output.extend(col_lines)
                output.append(');')
                state = 'after_create'
                i += 1

            else:
                ddl_body_lines.append(line)
                i += 1

        elif state == 'after_create':
            if re.match(r'(?i)INSERT\s+INTO', stripped):
                line = process_insert_line(line)
            if stripped:
                output.append(line)
            i += 1

    return '\n'.join(output)


def main():
    if len(sys.argv) < 2:
        print(f'Usage: py {os.path.basename(__file__)} <oracle_dir>')
        print()
        print('  Reads *.sql files from <oracle_dir>, converts Oracle SQL to')
        print('  PostgreSQL syntax, and writes output to a sibling "postgres"')
        print('  directory (created automatically if it does not exist).')
        sys.exit(1)

    oracle_dir = os.path.abspath(sys.argv[1])
    if not os.path.isdir(oracle_dir):
        print(f'Error: directory not found: {oracle_dir}')
        sys.exit(1)

    # Output to sibling 'postgres' directory
    parent_dir = os.path.dirname(oracle_dir)
    postgres_dir = os.path.join(parent_dir, 'postgres')
    os.makedirs(postgres_dir, exist_ok=True)
    print(f'Input:  {oracle_dir}')
    print(f'Output: {postgres_dir}')
    print()

    sql_files = sorted(glob.glob(os.path.join(oracle_dir, '*.sql')))
    if not sql_files:
        print('No .sql files found.')
        sys.exit(0)

    for sql_file in sql_files:
        fname = os.path.basename(sql_file)
        print(f'Processing {fname}...')
        with open(sql_file, 'r', encoding='utf-8') as f:
            content = f.read()
        result = convert_file(content)
        out_path = os.path.join(postgres_dir, fname)
        with open(out_path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(result)
        print(f'  -> {out_path}')

    print()
    print(f'Done. {len(sql_files)} file(s) converted.')


if __name__ == '__main__':
    main()
