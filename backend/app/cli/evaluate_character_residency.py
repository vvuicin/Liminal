"""Explain personal residency from public facts without changing projections."""
import argparse
import json
import os
from dataclasses import asdict
from datetime import UTC, date, datetime

import psycopg2

from app.residency.character_episodes import (
    DEFAULT_CHARACTER_EPISODE_CONFIG,
    CharacterEpisodeConfig,
)
from app.residency.character_store import load_character_assessments


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--system',required=True,action='append')
    parser.add_argument('--character-id',type=int)
    parser.add_argument('--as-of',type=date.fromisoformat,default=datetime.now(UTC).date())
    parser.add_argument('--config',help='JSON overrides for independent character episode parameters')
    args=parser.parse_args()
    config=DEFAULT_CHARACTER_EPISODE_CONFIG
    if args.config:
        with open(args.config) as f:
            config=CharacterEpisodeConfig(**(asdict(config)|json.load(f)))
    with psycopg2.connect(os.environ['DATABASE_URL']) as c:
        c.set_session(readonly=True,isolation_level='REPEATABLE READ')
        for name in args.system:
            with c.cursor() as q:
                q.execute('SELECT solar_system_id FROM wormhole_systems WHERE lower(j_name)=lower(%s)',(name,))
                row=q.fetchone()
                if row is None:
                    parser.error(f'unknown system {name}')
            results=load_character_assessments(c,as_of=args.as_of,system_id=row[0],
                                               config=config,character_id=args.character_id).get(row[0],{})
            payload=[{k:v for k,v in asdict(r).items() if k not in {'accepted_support','potential_support','boundary_provenance'}}
                     for r in results.values()]
            for item in payload:
                item['character_id']=item.pop('corporation_id')
            print(json.dumps({'system':name,'as_of':str(args.as_of),'config':asdict(config),
                              'characters':payload},default=str))


if __name__=='__main__':
    main()
