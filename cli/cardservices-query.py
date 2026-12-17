#!/usr/bin/env python3
"""MTU CS Gold (Illumia WebCard Center) card-tap ledger scraper.

Authentication is handled by csauth.py (macOS Keychain or env vars; set
up once with `python3 cardservices-query.py --login`). Legacy exported
cookie files are still supported via --input.
"""

import requests
from bs4 import BeautifulSoup
import json, csv, sys, argparse, getpass

import csauth
from csauth import bcolors


# Defaults (overridable via CLI flags)
output_format = "json"      # csv, tsv, json
output_path = None          # stdout if None
cookies_path = None         # legacy cookie-file mode
verbose = False


# ---------------------------------------------------------------- output

def write_ledger(rows):
    if output_format == "json":
        if not output_path:
            print(json.dumps(rows, ensure_ascii=False, indent=4))
        else:
            with open(output_path, 'w', encoding='utf-8') as f:
                json.dump(rows, f, ensure_ascii=False, indent=4)
            print(f"Data has been saved to {output_path}")
    elif output_format in ("tsv", "csv"):
        delimiter = '\t' if output_format == "tsv" else ','
        with open(output_path, 'w', newline='') as f:
            writer = csv.writer(f, delimiter=delimiter)
            for row in rows:
                writer.writerow(row)
        print(f"Data has been saved to {output_path}")
    else:
        sys.stderr.write(bcolors.FAIL + "No output file format specified!" + bcolors.ENDC + "\n")


def parse_ledger(html):
    soup = BeautifulSoup(html, 'html.parser')
    ledger_table = soup.find('table', {'id': 'ledger'})
    if not ledger_table:
        return None
    headers_row = None
    rows = []
    for row in ledger_table.find_all('tr'):
        cells = row.find_all(['th', 'td'])
        if not headers_row:
            headers_row = [cell.get_text(strip=True) for cell in cells]
        else:
            rows.append({h: cell.get_text(strip=True) for h, cell in zip(headers_row, cells)})
    return rows


# ---------------------------------------------------------------- main

def main():
    global output_format, output_path, cookies_path, verbose

    parser = argparse.ArgumentParser(description='MTU CS Gold card-tap ledger scraper')
    parser.add_argument('--login', action='store_true',
                        help='Interactively enter MTU credentials and store them in the macOS Keychain, then exit.')
    parser.add_argument('--input', '-i', help='Input cookie file location (legacy mode)')
    parser.add_argument('--cookie', '-c', choices=['json', 'netscape'], help='Cookie file format (netscape untested)')
    parser.add_argument('--format', '-f', choices=['json', 'csv', 'tsv'], help='Output format (json also prints to stdout when no --output given)')
    parser.add_argument('--output', '-o', type=str, help='Output file location, defaults to stdout if not specified.')
    parser.add_argument('--verbose', '-v', action='store_true', help='For debugging. Prints status codes and page contents.')
    args = parser.parse_args()

    if args.input:
        cookies_path = args.input
    cookie_format = args.cookie or "json"
    if args.format:
        output_format = args.format
    if args.output:
        output_path = args.output
    if args.verbose:
        verbose = True

    if args.login:
        user = csauth.load_username() or input("MTU username: ").strip()
        password = getpass.getpass("MTU password: ")
        csauth.save_credentials(user, password)
        print(bcolors.OKGREEN + f"Stored credentials for '{user}' in the macOS Keychain." + bcolors.ENDC)
        session = csauth.make_session()
        csauth.do_login(session, user, password)
        print(bcolors.OKGREEN + "Login verified — the scraper can now authenticate itself." + bcolors.ENDC)
        return

    session = csauth.make_session()

    # Legacy mode: load an exported cookie file if provided
    if cookies_path:
        if cookie_format == "json":
            data = json.loads(open(cookies_path).read())
            for c in data:
                session.cookies.set(c["name"], c["value"], domain=c["domain"], path=c.get("path", "/"))
        else:
            import http.cookiejar
            jar = http.cookiejar.MozillaCookieJar(cookies_path)
            jar.load()
            session.cookies = requests.cookies.cookiejar_from_jar(jar)

    try:
        response = csauth.get(csauth.LEDGER_URL, session=session)

        if verbose:
            print(response.status_code)
            print(response.text)

        if response.status_code != 200:
            sys.stderr.write(bcolors.FAIL + f"Failed to fetch the page. Status code: {response.status_code}" + bcolors.ENDC + "\n")
            sys.exit(1)

        rows = parse_ledger(response.text)
        if rows is None:
            if "/login/" in response.url or "CS Gold Login" in response.text:
                sys.stderr.write(bcolors.FAIL +
                                 "Error: redirected to the CS Gold login page. "
                                 "Run: python3 cardservices-query.py --login" + bcolors.ENDC)
            else:
                sys.stderr.write(bcolors.FAIL + 'Table with ID "ledger" not found on the page.' + bcolors.ENDC)
            sys.exit(1)

        if not rows:
            sys.stderr.write(bcolors.WARNING + "No transactions found in the ledger table." + bcolors.ENDC)
        else:
            write_ledger(rows)

    except csauth.AuthError as e:
        sys.stderr.write(bcolors.FAIL + f"Auth error: {e}" + bcolors.ENDC + "\n")
        sys.exit(1)
    except requests.exceptions.RequestException as e:
        sys.stderr.write(bcolors.FAIL + f"Network error: {e}" + bcolors.ENDC + "\n")
        sys.exit(1)


if __name__ == "__main__":
    main()