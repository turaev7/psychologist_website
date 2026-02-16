"""My first Neural Networks"""
import os
os.environ['TF_CPP_MIN_LOG_LEVEL'] = '3' # Turn off warnings
os.environ['CUDA_VISIBLE_DEVICES'] = '' # '-1' su CPU ''su GPU
os.environ['TF_DETERMINISTIC_OPS'] = '1' # deterministic (fix seed)
import numpy as np
import random as rn
import tensorflow as tf
from tensorflow.keras.datasets import mnist
from tensorflow.keras.utils import to_categorical
from tensorflow.keras.models import Sequential, Model
from tensorflow.keras.layers import Activation, InputLayer, Dense, Flatten
from tensorflow.keras.utils import model_to_dot
from tensorflow.python.keras.callbacks import EarlyStopping
import matplotlib.pyplot as plt
import itertools
# Fix all seeds
np.random.seed(42) # Numpy fixed random seed
rn.seed(12345) # Python's random generator
tf.random.set_seed(12) # Set Tensorflow random seed
def dataset():
""" ======= Download and Prepare the MNIST dataset ========="""
(x_train, y_train), (x_test, y_test) = mnist.load_data()
# x_train -->[60000, 28, 28]; y_train -->[10000, 28, 28]
# Normalize pixel values to be between 0 and 1
x_train = x_train / 255
x_test = x_test / 255
# Converts a class vector (integers) to binary class matrix
y_train_hot = to_categorical(y_train)
y_test_hot = to_categorical(y_test)
return (x_train, y_train_hot), (x_test, y_test_hot)
def plot_dataset(x_train, y_train, class_names):
plt.figure(figsize=(10, 10))
for i in range(25):
plt.subplot(5, 5, i + 1)
plt.xticks([])
plt.yticks([])
plt.grid(False)
plt.imshow(x_train[i], cmap='gray')
plt.xlabel(class_names[int(np.argwhere(y_train[i] == 1))])
def modelFNN(number_classes):
""" ======= Create NN model ======== """
model = Sequential()
model.add(InputLayer(input_shape=(28, 28, 1), name='InputLayer'))model.add(Flatten(name='Flatten'))
model.add(Dense(units=64, name='FC64'))
model.add(Activation('relu', name='ReLU_64'))
model.add(Dense(units=128, name='FC128'))
model.add(Activation('relu', name='ReLU_128'))
model.add(Dense(units=number_classes, name='FC10'))
model.add(Activation('softmax', name='Softmax'))
model.summary()
return model
def compile_training(model, x_train, y_train, epochs):
""" ======== Compile and train the model ======== """
# optimizer=keras.optimizers.Adam(learning_rate=1e-3)
model.compile(loss='categorical_crossentropy', optimizer='adam', metrics=['accuracy'])
print('\n\nStart processing ...\n\n')
history = model.fit(x_train, y_train, epochs=epochs, batch_size=128,
validation_split=0.2) # Uses 20% of the training data for validation
return history
def compile_training_EarlyStop(model, x_train, y_train, epochs):
""" ======== Compile and train the model with early-stop======== """
model.compile(loss='categorical_crossentropy', optimizer='adam', metrics=['accuracy'])
print('\n\nStart processing ...\n\n')
es = EarlyStopping(monitor='val_loss', mode='min', verbose=1,
patience=10) # If val_loss does not improve for 10 consecutive epochs, training will stop early
history = model.fit(x_train, y_train, epochs=epochs, batch_size=128, validation_split=0.2, callbacks=[es])
return history
def save_plot_model(path, model):
print('\nAll done! \nSaving the model\n')
model.save(path + 'model.h5')
dot = model_to_dot(model, show_shapes=True)
dot.write_png(path + '/model.png')
def plot_accuracy(path, history):
""" ======= Plot accuracy ======== """
plt.figure(figsize=(15, 5))
plt.plot(history.history['accuracy'], 'r', label='train accuracy')
plt.plot(history.history['val_accuracy'], 'b', label='validation acc')
plt.title('Model Accuracy')
plt.ylabel('Accuracy')
plt.xlabel('Epochs')
plt.legend()
plt.savefig(path + 'accuracy.png')def plot_loss(path, history):
""" ======= Plot loss ========== """
plt.figure(figsize=(15, 5))
plt.plot(history.history['loss'], 'r', label='train loss')
plt.plot(history.history['val_loss'], 'b', label='validation loss')
plt.title('Model loss')
plt.ylabel('Loss')
plt.xlabel('Epochs')
plt.legend()
plt.savefig(path + 'loss.png')
def evaluate_model(model, x_test, y_test):
test_loss, test_acc = model.evaluate(x_test, y_test, verbose=0)
print('\nTest accuracy:', test_acc)
"""" =============== Plot some predictions =============== """
def plot_image(i, predictions_array, true_label, img):
class_names = ['0', '1', '2', '3', '4', '5', '6', '7', '8', '9']
true_label, img = true_label[i], img[i]
plt.grid(False)
plt.xticks([])
plt.yticks([])
plt.imshow(img, cmap=plt.cm.binary)
predicted_label = np.argmax(predictions_array)
true_label = np.argmax(true_label)
if predicted_label == true_label:
color = 'blue'
else:
color = 'red'
plt.xlabel("{} {:2.0f}% ({})".format(class_names[predicted_label],
100 * np.max(predictions_array),
class_names[true_label]), color=color)
def plot_value_array(i, predictions_array, true_label):
true_label = true_label[i]
true_label = np.argmax(true_label)
plt.grid(False)
plt.xticks(range(10))
plt.yticks([])
thisplot = plt.bar(range(10), predictions_array, color="#777777")
plt.ylim([0, 1])
predicted_label = np.argmax(predictions_array)
thisplot[predicted_label].set_color('red')
thisplot[true_label].set_color('blue')
def plot_predictions(model, x_test, y_test):
predictions = model.predict(x_test)# Plot the first X test images, their predicted labels, and the true labels.
# Color correct predictions in blue and incorrect predictions in red.
num_rows = 5
num_cols = 3
num_images = num_rows * num_cols
plt.figure(figsize=(2 * 2 * num_cols, 2 * num_rows))
for i in range(num_images):
plt.subplot(num_rows, 2 * num_cols, 2 * i + 1)
plot_image(i, predictions[i], y_test, x_test)
plt.subplot(num_rows, 2 * num_cols, 2 * i + 2)
plot_value_array(i, predictions[i], y_test)
plt.tight_layout()
return predictions
""" =============== Compute and Plot Confusion Matrix ================= """
def compute_cm(predictions, y_test):
pred = np.argmax(predictions, axis=1)
y_test2 = np.argmax(y_test, axis=1)
cm = np.zeros((10, 10)).astype(int)
for i in range(len(pred)):
cm[y_test2[i]][pred[i]] += 1
return cm
def plot_confusion_matrix(cm, classes, normalize=False, title='Confusion matrix', cmap=plt.cm.Blues):
if normalize:
cm = cm.astype('float') / cm.sum(axis=1)[:, np.newaxis]
print("Normalized confusion matrix")
else:
print('Confusion matrix, without normalization')
print(cm)
plt.figure()
plt.imshow(cm, interpolation='nearest', cmap=cmap)
plt.title(title)
plt.colorbar()
tick_marks = np.arange(len(classes))
plt.xticks(tick_marks, classes, rotation=45)
plt.yticks(tick_marks, classes)
fmt = '.2f' if normalize else 'd'
thresh = cm.max() / 2.
for i, j in itertools.product(range(cm.shape[0]), range(cm.shape[1])):
plt.text(j, i, format(cm[i, j], fmt),
horizontalalignment="center",
color="white" if cm[i, j] > thresh else "black")
plt.ylabel('True label')
plt.xlabel('Predicted label')
plt.tight_layout()
def main():# Create the folder to save the results
path_res = 'Results/'
os.makedirs(path_res, exist_ok=True)
# Dataset
class_names = np.arange(0, 10) # ['0', '1', '2', '3', '4', '5', '6', '7', '8', '9']
(x_train, y_train), (x_test, y_test) = dataset()
plot_dataset(x_train, y_train, class_names)
plt.show()
# Parameters
number_classes = y_train.shape[1]
epochs = 10
# Neural networks model and training
model = modelFNN(number_classes)
history = compile_training(model, x_train, y_train, epochs)
# history = compile_training_EarlyStop(model, x_train, y_train, 1000)
save_plot_model(path_res, model)
plt.show()
plot_accuracy(path_res, history)
plot_loss(path_res, history)
plt.show()
# Test
evaluate_model(model, x_test, y_test)
predictions = plot_predictions(model, x_test, y_test)
cm = compute_cm(predictions, y_test)
plot_confusion_matrix(cm, classes=class_names, title='Confusion matrix')
plt.show()
if __name__ == "__main__":
main()