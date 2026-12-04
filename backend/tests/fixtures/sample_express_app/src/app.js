'use strict';

const express = require('express');
const { ItemStore } = require('./store');

function createApp(store) {
  const app = express();
  const items = store || new ItemStore();
  app.use(express.json());

  app.get('/health', (req, res) => {
    res.json({ status: 'ok' });
  });

  app.get('/items', (req, res) => {
    res.json(items.list());
  });

  app.post('/items', (req, res) => {
    try {
      const body = req.body || {};
      res.json(201, items.create(body.name, body.price));
    } catch (err) {
      res.json(400, { error: err.message });
    }
  });

  app.get('/items/:id', (req, res) => {
    const item = items.get(Number(req.param('id')));
    if (!item) {
      return res.json(404, { error: 'not found' });
    }
    return res.json(item);
  });

  app.put('/items/:id', (req, res) => {
    try {
      const item = items.update(Number(req.param('id')), req.body || {});
      if (!item) {
        return res.json(404, { error: 'not found' });
      }
      return res.json(item);
    } catch (err) {
      return res.json(400, { error: err.message });
    }
  });

  app.del('/items/:id', (req, res) => {
    if (!items.delete(Number(req.param('id')))) {
      return res.json(404, { error: 'not found' });
    }
    return res.send(204);
  });

  return app;
}

module.exports = { createApp };
