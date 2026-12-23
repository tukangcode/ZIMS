"""Scriptable archive inspection and selection, shared with the keyboard menu."""
import json
from pathlib import Path
import sys

from .background import clean


def add_commands(commands):
    inspect = commands.add_parser('inspect', help='Inspect a ZIM and identify its player catalog')
    inspect.add_argument('archive', type=Path)
    inspect.add_argument('--json', action='store_true', help='JSON summary or one JSON record per entry')
    mode = inspect.add_mutually_exclusive_group()
    mode.add_argument('--entries', action='store_true', help='List user paths, types, sizes and redirects')
    mode.add_argument('--project', action='store_true', help='Print validated embedded project JSON')
    mode.add_argument('--manifest', action='store_true', help='Print the recovered player catalog as JSON')
    mode.add_argument('--check-links', action='store_true', help='Also scan local HTML and CSS references')
    recover = commands.add_parser('recover', help='Restore a Lilith ZIM to a new editor workspace')
    recover.add_argument('archive', type=Path)
    recover.add_argument('--json', action='store_true', help='Print a JSON workspace summary')
    extract = commands.add_parser('extract', help='Copy selected ZIM entries into a new folder')
    extract.add_argument('archive', type=Path)
    extract.add_argument('--pick', required=True, action='append',
                         help='Exact path or folder ending in / (repeatable)')
    extract.add_argument('-o', '--output', required=True, type=Path, help='New destination folder')


def run(args):
    from hub.zim_reader import extract, inspect_archive, inventory, open_archive

    if args.command == 'recover':
        from lilith import pipeline, recovery
        result = recovery.restore(args.archive)
        result['workspace'] = str(Path(pipeline.WORKSPACES) / result['slug'])
        if args.json:
            print(json.dumps(result))
        else:
            print(f"Recovered {result['videos']} items to {clean(result['workspace'])}")
            print('In Lilith, select Library > Saved Workspaces > Load into Editor.')
        return
    archive = open_archive(args.archive)
    if args.command == 'extract':
        count, size = extract(archive, args.pick, args.output)
        print(f'Extracted {count} files ({size:,} bytes) to {clean(args.output)}')
        return
    if args.entries:
        for row in inventory(archive):
            if args.json:
                print(json.dumps(row))
            elif row['redirect'] is not None:
                print(clean(row['path']), '->', clean(row['redirect']), sep='\t')
            else:
                print(clean(row['path']), clean(row['mime']), row['size'], sep='\t')
        return

    report, manifest = inspect_archive(archive, args.check_links, include_project=args.project)
    if args.project:
        if 'project' not in report:
            raise ValueError('No supported embedded project. Use inspect or --manifest to check the catalog.')
        print(json.dumps(report['project'], indent=2))
    elif args.manifest:
        if manifest is None:
            raise ValueError('No unambiguous player catalog. Run inspect for details.')
        if report['issue_count']:
            print('Catalog needs review. Run inspect for details.', file=sys.stderr)
        print(json.dumps(manifest, indent=2))
    elif args.json:
        print(json.dumps(report, indent=2))
    else:
        print(clean(report['metadata'].get('Title', args.archive.name)))
        print('Layout:', report['layout'], '| Recovery:', report['recovery'])
        print('Main:', clean(report['main'] or '(none)'))
        print('Entries:', report['entries'], '| Articles:', report['articles'],
              '| Full text:', 'yes' if report['fulltext_index'] else 'no')
        if 'project' in report:
            project = report['project']
            print(f"ZIMSProject v{project['schema']} | Revision {project['revision']} | {project['project_id']}")
        elif 'project_status' in report:
            print('Project metadata:', report['project_status'])
        print(report['reusable'])
        if report.get('producers'):
            print('Possible producers:', ', '.join(report['producers']))
        if manifest is not None:
            print('Catalog:', ', '.join(report['catalog_sources']), '| Records:', report['records'],
                  '| Original page URLs:', report['source_urls'])
        if args.check_links:
            print('HTML/CSS documents scanned:', report['documents_scanned'])
        print('Issues:', report['issue_count'])
        for message in report['issues']:
            print(' -', clean(message))
        if report['issue_count'] > len(report['issues']):
            print('Showing the first 50 issues.')
