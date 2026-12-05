"""Constants for the Basket Compare integration."""

from datetime import timedelta

DOMAIN = "basket_compare"

CONF_IMAP_SERVER = "imap_server"
CONF_IMAP_PORT = "imap_port"
CONF_FOLDER = "folder"
CONF_SENDER = "sender"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_SPLIT_THRESHOLD = "split_threshold"

DEFAULT_IMAP_SERVER = "imap.gmail.com"
DEFAULT_IMAP_PORT = 993
DEFAULT_FOLDER = "INBOX"
DEFAULT_SENDER = "online@hazi-hinam.co.il"
DEFAULT_SCAN_INTERVAL = 30  # minutes
DEFAULT_SPLIT_THRESHOLD = 30.0  # shekels

# The mailbox is cheap to check and an order changes when the household edits it; prices
# move more slowly, and looking up fifty products is fifty requests to Yochananof.
PRICE_REFRESH = timedelta(hours=6)

# Hatzi Hinam publishes its files every few hours; a basket only needs them fresh enough
# for today's barcodes and deals, and the price file is half a megabyte.
HAZI_HINAM_REFRESH = timedelta(hours=6)

# Searches at once against Yochananof. Enough to finish a basket in seconds, few enough
# not to look like a scraper.
LOOKUP_CONCURRENCY = 4

STORAGE_KEY = f"{DOMAIN}.matches"
STORAGE_VERSION = 1

SERVICE_REFRESH = "refresh"
SERVICE_SET_MATCH = "set_match"
SERVICE_SEND_TO_YOCHANANOF = "send_to_yochananof"

ATTR_ENTRY_ID = "entry_id"
ATTR_ITEM = "item"
ATTR_SKU = "sku"
ATTR_IGNORE = "ignore"
ATTR_WHICH = "which"
ATTR_YOCHANANOF_ENTRY_ID = "yochananof_entry_id"

WHICH_CHEAPER = "cheaper"
WHICH_DEALS = "deals"
WHICH_ALL = "all"
