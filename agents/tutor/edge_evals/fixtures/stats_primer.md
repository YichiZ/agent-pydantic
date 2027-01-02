# 1. Screening Tests

## 1.1 Sensitivity and specificity

Sensitivity is the share of people with the condition whom the test marks positive. Specificity is the share of people without the condition whom the test marks negative. Neither depends on how common the condition is.

## 1.2 Predictive value

Positive predictive value (PPV) is the share of positive results that are true. It does depend on how common the condition is. For a rare condition, most positives can be false even with a good test, because the healthy group is so large.

PPV = (sens × prev) / (sens × prev + (1 − spec) × (1 − prev))

## 1.3 Worked example

In the Halden screening study the test had sensitivity 90% and specificity 95%, and 2% of the town had the condition. In a town of 10,000, 200 people have it and 180 of them test positive. Of the 9,800 without it, 490 test positive. So 180 of 670 positives are true: the PPV is about 27%.

# 2. Choosing a Threshold

## 2.1 The trade-off

Lowering the threshold for a positive result raises sensitivity and lowers specificity. No threshold improves both. Improving both needs a better test.

## 2.2 When to prefer sensitivity

Prefer sensitivity when a missed case is costly and the follow-up test is cheap and safe. Prefer specificity when the treatment itself is harmful.

# 3. Two Tests

## 3.1 In series

In a series design a person counts as positive only if both tests are positive. This raises specificity and lowers sensitivity.

## 3.2 In parallel

In a parallel design a person counts as positive if either test is positive. This raises sensitivity and lowers specificity.

## 3.3 Independence

These rules give exact numbers only if the tests err independently. If both tests are fooled by the same thing, a second test adds much less than the arithmetic suggests.

# 4. Common Mistakes

## 4.1 Base rate neglect

People read a 90% sensitive test as "a positive result means a 90% chance of illness". That confuses the chance of a positive given illness with the chance of illness given a positive.

## 4.2 Spectrum bias

A test tried only on very sick patients and very healthy volunteers looks better than it will on the doubtful cases seen in practice.
