from bs4 import BeautifulSoup
import requests


def decode_secret_message(doc_url):
  response = requests.get(doc_url)
  response.raise_for_status()
  soup = BeautifulSoup(response.text, "html.parser")
  table = soup.find("table")
  if not table:
    print("No table found in the document.")
    return
  rows = table.find_all("tr")

  data = []
  max_x = 0
  max_y = 0
  for row in rows:
    cols = row.find_all("td")
    if len(cols) >= 3:
      try:
        char = cols[1].text.strip()  
        x = int(cols[0].text.strip())  
        y = int(cols[2].text.strip())  

        data.append((x, y, char))
        max_x = max(max_x, x)
        max_y = max(max_y, y)
      except ValueError:
         continue
  grid = [[" " for _ in range(max_x + 1)] for _ in range(max_y + 1)]
  for x, y, char in data:
    grid[y][x] = char
  print("--- Decoded Secret Message ---")
  for y in range(max_y, -1, -1):
    print("".join(grid[y]))


# Run the function with the assessment document URL
url = "https://docs.google.com/document/d/e/2PACX-1vSvM5gDlNvt7npYHhp_XfsJvuntUhq184By5xO_pA4b_gCWeXb6dM6ZxwN8rE6S4ghUsCj2VKR21oEP/pub"
decode_secret_message(url)