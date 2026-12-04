'use strict';

class ItemStore {
  constructor() {
    this.items = new Map();
    this.nextId = 1;
  }

  static validate(name, price) {
    if (typeof name !== 'string' || !name.trim()) {
      throw new Error('name is required');
    }
    const value = Number(price === undefined ? 0 : price);
    if (Number.isNaN(value)) {
      throw new Error('price must be a number');
    }
    if (value < 0) {
      throw new Error('price must be >= 0');
    }
    return { name: name.trim(), price: value };
  }

  list() {
    return Array.from(this.items.values()).map((item) => ({ ...item }));
  }

  get(id) {
    const item = this.items.get(id);
    return item ? { ...item } : null;
  }

  create(name, price) {
    const clean = ItemStore.validate(name, price);
    const item = { id: this.nextId++, ...clean };
    this.items.set(item.id, item);
    return { ...item };
  }

  update(id, data) {
    const current = this.items.get(id);
    if (!current) {
      return null;
    }
    const clean = ItemStore.validate(
      data.name === undefined ? current.name : data.name,
      data.price === undefined ? current.price : data.price,
    );
    Object.assign(current, clean);
    return { ...current };
  }

  delete(id) {
    return this.items.delete(id);
  }
}

module.exports = { ItemStore };
