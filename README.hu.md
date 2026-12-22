# repo-manager

Biztonságos parancssori eszközök GitHub organization repository-k kezeléséhez.

A repository-módosításokat JSON konfigurációs állomány vezérli, így a kívánt beállítások a kód szerkesztése nélkül változtathatók.

Elsődleges dokumentáció: [README.md](README.md)

## Követelmények

- Python 3.13 vagy újabb
- [uv](https://docs.astral.sh/uv/)
- GitHub token, amellyel listázhatók az organization repository-k, és módosíthatók az adminisztrációs beállítások
- macOS, Linux vagy Windows

## Telepítés

```bash
uv sync --locked
uv run repo-manager --help
```

## Hitelesítés

A CLI soha nem fogad el tokent parancssori argumentumként.

A hitelesítő adatokat ebben a sorrendben keresi:

1. `GH_TOKEN`
2. `GITHUB_TOKEN`
3. `gh auth token` a GitHub CLI-ből

Ajánlott fine-grained token jogosultságok:

- Organization / repository **Metadata**: read
- Repository **Contents**: read and write (a merge beállítások olvasásához)
- Repository **Administration**: write (a merge beállítások módosításához)

Klasszikus tokennél privát repository-khoz a `repo` scope szükséges.

Tokent vagy más titkot ne tegyél a konfigurációs állományba.

## Konfiguráció

Az alapértelmezett konfigurációs állomány a munkakönyvtárban lévő [`repo-manager.json`](repo-manager.json).

Keresési sorrend:

1. `--config PATH`
2. `REPO_MANAGER_CONFIG`
3. `./repo-manager.json`

Példa:

```json
{
  "github": {
    "organization": "cloudmentor-hu"
  },
  "selection": {
    "include_archived": false,
    "repositories": [],
    "exclude": []
  },
  "settings": {
    "merge": {
      "allow_squash_merge": true,
      "allow_merge_commit": false,
      "allow_rebase_merge": false,
      "delete_branch_on_merge": true
    },
    "pull_request": {
      "required": true,
      "required_approving_review_count": 0
    }
  }
}
```

Csak a `settings.merge` alatt megadott kulcsok érvényesülnek. A kihagyott kulcsok változatlanok maradnak.

- `allow_squash_merge`: **Squash and merge** engedélyezése
- `allow_merge_commit`: merge commit engedélyezése
- `allow_rebase_merge`: rebase merge engedélyezése
- `delete_branch_on_merge`: **Automatically delete head branches**

A `settings.pull_request` a default branch-et a `repo-manager` nevű repository rulesettel védi:

- `required`: a merge előtt kötelező a pull request
- `required_approving_review_count`: a kötelező review-k száma; `0` esetén a PR kötelező, de approve nem kell

A `selection.repositories` a felsorolt nevekre szűkít. Üres lista esetén az organization minden repository-ja bekerül. A `selection.exclude` kihagyja a megadott repository-kat.

A CLI kapcsolók felülírják a megfelelő konfigurációs értékeket: `--org`, `--repo`, `--include-archived`.

## A konfigurált beállítások alkalmazása

A parancs alapértelmezés szerint dry run. Írás csak `--apply` kapcsolóval történik.

```bash
# Előnézet a konfigurált organization minden nem archivált repository-jára
uv run repo-manager repos apply

# Másik konfigurációs állomány használata
uv run repo-manager repos apply --config ./repo-manager.json

# Előnézet egyetlen repository-ra
uv run repo-manager repos apply --repo repo-manager

# Változások írása interaktív megerősítés után
uv run repo-manager repos apply --apply

# Nem interaktív alkalmazás, például automatizálásban
uv run repo-manager repos apply --apply --yes
```

Az archivált repository-kat a parancs kihagyja, kivéve ha a `selection.include_archived` vagy a `--include-archived` be van kapcsolva. A letiltott repository-kat mindig kihagyja.

## Biztonsági alapértékek

- Dry run, amíg nincs `--apply`
- Írás előtt megerősítés; ha a stdin nem TTY, kötelező a `--yes`
- Csak HTTPS GitHub API, TLS ellenőrzéssel
- Redirect és lapozási linkeknél azonos origin ellenőrzés
- A tokenek és a GitHub `temp_clone_token` értékek soha nem kerülnek naplóba
- Szigorú organization-, repository-név- és konfiguráció-ellenőrzés
- Az ismeretlen vagy duplikált JSON kulcsokat a program elutasítja

A biztonsági modell: [SECURITY.md](SECURITY.md)

## Fejlesztés

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run pytest
uv audit --locked
```

A pull requestek ugyanezeket az ellenőrzéseket futtatják macOS, Linux és Windows környezetben.

## Licenc

MIT. Lásd: [LICENSE](LICENSE).
