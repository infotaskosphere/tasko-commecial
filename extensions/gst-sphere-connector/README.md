# GST Sphere Connector (Chrome extension)

Sends the GSTR-1, GSTR-3B and GSTR-2B files you download from gst.gov.in straight into
Task-O-Sphere → GST Sphere. Free: it uses your own portal login (you solve the captcha);
it does not call any portal API by itself and never sends PDFs, challans or other sites' files.

## Install (until it is on the Chrome Web Store)
1. In Task-O-Sphere: GST Sphere → Portal Connect → Browser extension → Download.
2. Unzip it. Open `chrome://extensions`, switch on **Developer mode**, click **Load unpacked**
   and choose the unzipped folder.
3. In Portal Connect create a connector code, open the extension, paste the code, Connect.

## Filling the portal login from the Password Vault (optional)
When the connector code is created with "Fill GST portal logins from the Password Vault", the popup's
**Fill GST login** button fills the username and password saved in the vault for the chosen GSTIN on the
gst.gov.in login page; you type the captcha. It works only with the vault rights of the person who made the
code, and every fill is recorded in the vault's access log. Logins are saved to the vault from GST Sphere
(Portal Connect → GSP, or any "Fetch via GSP" panel).

## How files are handled
* Downloads from `*.gst.gov.in` URLs are read again with the open portal session.
* Files the portal builds in the page (Blob downloads) are handed over when the page saves them.
* The server recognises each file by content, keeps it in the company's portal inbox and files it
  into the GSTR-9 workspace of the same GSTIN and year. Files of other GSTINs stay in the inbox.

## Build the download
`python3 extensions/package_connector.py` writes `frontend/public/downloads/gst-sphere-connector.zip`.
