// Keep the operator's token in memory for this dashboard tab.
let accessToken = ''

export function getAccessToken() {
  return accessToken
}

export function setAccessToken(token) {
  accessToken = token
}
