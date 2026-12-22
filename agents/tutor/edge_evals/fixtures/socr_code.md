# 1. Queues in Tarn

Tarn is a small language for controlling greenhouse pumps.

## 1.1 Making a queue

`queue q[3]` makes a queue with room for three items. The size is fixed: it cannot grow later.

## 1.2 Push and pull

`push q, x` adds `x` at the back. `pull q` removes the item at the front and returns it. So a queue gives items back in the order they went in.

## 1.3 Full and empty

`push` on a full queue doesn't fail and doesn't wait: it drops the oldest item, at the front, and then adds the new one at the back. `pull` on an empty queue returns `nil` at once. Use `wait pull q` to stop until an item arrives.

## 1.4 Peek

`peek q` returns the front item and leaves it in the queue. Two peeks in a row return the same item.

## 1.5 Example

```
queue q[2]
push q, "a"
push q, "b"
push q, "c"
print pull q
print pull q
print pull q
```

This prints `b`, then `c`, then `nil`. The third push dropped `a` because the queue had room for two.

# 2. Timers

## 2.1 every

`every 5s { ... }` runs its block each five seconds. If the block is still running, that round is skipped.
