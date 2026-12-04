const http = require('http');
http.createServer((req, res) => {
  if (req.method !== 'POST' || req.url !== '/v1/chat/completions') {
    res.writeHead(501);
    return res.end();
  }
  req.resume();
  // A delayed dependency reply; production code must cancel optional polish.
  setTimeout(() => {
    res.writeHead(200, {'Content-Type': 'application/json'});
    res.end(JSON.stringify({choices: [{message: {content: '{}'}, finish_reason: 'stop'}]}));
  }, 1000);
}).listen(process.env.PORT || 4501);
