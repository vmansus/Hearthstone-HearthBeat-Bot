"""Product identity, separate from adapters and third-party attribution."""
PRODUCT_NAME = 'HearthBeat Bot'
PRODUCT_ID = 'EmberArk'
PRODUCT_VERSION = '0.3.0-rc4'
WINDOW_TITLE = 'HearthBeat Bot · Hearthstone Assistant'
GUI_EXECUTABLE = 'EmberArk.exe'
WORKER_EXECUTABLE = 'EmberArkWorker.exe'
LEGACY_WORKER_EXECUTABLE = 'HSLegendArriverWorker.exe'
WORKER_EXECUTABLES = {WORKER_EXECUTABLE.casefold(), LEGACY_WORKER_EXECUTABLE.casefold()}

CLASS_NAMES = {'WARRIOR':'战士','MAGE':'法师','ROGUE':'潜行者','DRUID':'德鲁伊',
    'HUNTER':'猎人','PALADIN':'圣骑士','PRIEST':'牧师','SHAMAN':'萨满祭司',
    'WARLOCK':'术士','DEMONHUNTER':'恶魔猎手','DEATHKNIGHT':'死亡骑士'}
MODE_NAMES = {'standard':'标准','wild':'狂野','classic':'经典','twist':'幻变','unknown':'未知'}
