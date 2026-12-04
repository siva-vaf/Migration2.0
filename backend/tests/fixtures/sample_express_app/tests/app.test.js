'use strict';

const request = require('supertest');
const { createApp } = require('../src/app');

describe('items API', () => {
  let app;

  beforeEach(() => {
    app = createApp();
  });

  test('health', async () => {
    const res = await request(app).get('/health');
    expect(res.status).toBe(200);
    expect(res.body).toEqual({ status: 'ok' });
  });

  test('create and get', async () => {
    const created = await request(app).post('/items').send({ name: 'pen', price: 1.5 });
    expect(created.status).toBe(201);
    expect(created.body).toEqual({ id: 1, name: 'pen', price: 1.5 });
    const fetched = await request(app).get('/items/1');
    expect(fetched.status).toBe(200);
    expect(fetched.body.name).toBe('pen');
  });

  test('list', async () => {
    await request(app).post('/items').send({ name: 'a' });
    await request(app).post('/items').send({ name: 'b', price: 2 });
    const res = await request(app).get('/items');
    expect(res.status).toBe(200);
    expect(res.body.map((i) => i.name)).toEqual(['a', 'b']);
  });

  test('create invalid', async () => {
    const res = await request(app).post('/items').send({ price: 3 });
    expect(res.status).toBe(400);
    expect(res.body).toEqual({ error: 'name is required' });
    const negative = await request(app).post('/items').send({ name: 'x', price: -1 });
    expect(negative.status).toBe(400);
  });

  test('update', async () => {
    await request(app).post('/items').send({ name: 'pen', price: 1 });
    const res = await request(app).put('/items/1').send({ price: 2 });
    expect(res.status).toBe(200);
    expect(res.body).toEqual({ id: 1, name: 'pen', price: 2 });
    const missing = await request(app).put('/items/99').send({ price: 2 });
    expect(missing.status).toBe(404);
  });

  test('delete', async () => {
    await request(app).post('/items').send({ name: 'pen' });
    const res = await request(app).delete('/items/1');
    expect(res.status).toBe(204);
    const after = await request(app).get('/items/1');
    expect(after.status).toBe(404);
  });

  test('get missing', async () => {
    const res = await request(app).get('/items/42');
    expect(res.status).toBe(404);
    expect(res.body).toEqual({ error: 'not found' });
  });
});
